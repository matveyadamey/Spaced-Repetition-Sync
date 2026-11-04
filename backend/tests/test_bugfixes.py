from datetime import UTC, date, datetime
from html import escape
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Dispatcher
from aiogram.client.bot import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import Update
from app.bot.card_media import TELEGRAM_TEXT_LIMIT, send_card_content
from app.bot.handlers import decks, errors, onboarding, review, router, settings, utils
from app.bot.handlers.utils import DeckManagementStates
from app.models.card import Card
from app.models.progress import Progress
from app.models.user import User
from app.schemas.sync import SyncCardIn
from app.services import notification_service
from app.services.review_service import (
    get_current_card,
    has_reviewed_cards,
    list_reviewable_decks,
    rate_current_card,
    reset_progress,
    start_review_session,
)
from app.services.sync_service import sync_cards
from sqlalchemy import select
from sqlalchemy.dialects import postgresql


class SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def patch_sessions(monkeypatch, session):
    for module in (review, utils, onboarding, settings, decks):
        monkeypatch.setattr(module, "AsyncSessionLocal", lambda: SessionContext(session))


def make_message(user_id=1001, **extra):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        answer=AsyncMock(),
        answer_rich=AsyncMock(),
        answer_document=AsyncMock(),
        delete=AsyncMock(),
        edit_text=AsyncMock(),
        edit_caption=AsyncMock(),
        **extra,
    )


def make_callback(data, user_id=1001):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        data=data,
        message=make_message(user_id),
        answer=AsyncMock(),
    )


async def seed(session, user, *questions, source_file="a.md"):
    await sync_cards(
        session,
        user,
        source_file=source_file,
        deck=None,
        cards=[SyncCardIn(question=q, answer="a") for q in questions],
    )


async def rate_all(session, user, *ratings):
    """Rate cards with the given scores and return their ids in the same order."""
    current = await start_review_session(session, user, deck_id=None)
    ids = list(current.card_ids)
    for card_id, q in zip(ids, ratings, strict=True):
        await rate_current_card(session, current, card_id, q)
    return ids


async def make_all_due(session):
    for row in (await session.execute(select(Progress))).scalars():
        row.next_review = date.today()
    await session.commit()


@pytest.mark.asyncio
async def test_difficulty_modes_match_their_names(session, user_with_token):
    user, _ = user_with_token
    await seed(session, user, "hard?", "medium?", "easy?")
    hard, medium, easy = await rate_all(session, user, 1, 3, 5)
    await make_all_due(session)

    easy_only = await start_review_session(session, user, deck_id=None, difficulty=1)
    assert easy_only.card_ids == [easy]

    easy_medium = await start_review_session(session, user, deck_id=None, difficulty=2)
    assert set(easy_medium.card_ids) == {easy, medium}

    everything = await start_review_session(session, user, deck_id=None, difficulty=3)
    assert set(everything.card_ids) == {hard, medium, easy}


@pytest.mark.asyncio
async def test_forgotten_card_waits_for_its_date(session, user_with_token):
    user, _ = user_with_token
    await seed(session, user, "hard?", "other?")
    hard, other = await rate_all(session, user, 1, 5)

    # Both cards are scheduled for later, so there is nothing to review today.
    assert await start_review_session(session, user, deck_id=None) is None

    await make_all_due(session)
    current = await start_review_session(session, user, deck_id=None)
    assert hard in current.card_ids


@pytest.mark.asyncio
async def test_forgotten_card_does_not_use_new_cards_limit(session, user_with_token, monkeypatch):
    monkeypatch.setattr("app.services.review_service.settings.max_new_cards_per_session", 1)
    user, _ = user_with_token
    await seed(session, user, "hard?")
    (hard,) = await rate_all(session, user, 1)
    await make_all_due(session)
    await seed(session, user, "new?", source_file="b.md")

    current = await start_review_session(session, user, deck_id=None)

    assert hard in current.card_ids
    assert len(current.card_ids) == 2


@pytest.mark.asyncio
async def test_reset_returns_cards_to_new(session, user_with_token):
    user, _ = user_with_token
    await seed(session, user, "q?")
    await rate_all(session, user, 5)
    assert await has_reviewed_cards(session, user, None)

    await reset_progress(session, user)

    assert not await has_reviewed_cards(session, user, None)
    progress = (await session.execute(select(Progress))).scalar_one()
    assert progress.last_reviewed_at is None
    assert (await start_review_session(session, user, deck_id=None)) is not None


@pytest.mark.asyncio
async def test_deck_picker_shows_only_decks_with_cards_today(session, user_with_token):
    user, _ = user_with_token
    await seed(session, user, "q?")
    assert await list_reviewable_decks(session, user)

    await rate_all(session, user, 5)

    assert await list_reviewable_decks(session, user) == []


@pytest.mark.asyncio
async def test_cmd_review_says_when_nothing_is_due(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "q?")
    await rate_all(session, user, 5)

    callback = make_callback("menu_review")
    await review.cmd_review(callback)

    assert "На сегодня всё" in callback.message.edit_text.await_args.args[0]


@pytest.mark.asyncio
async def test_difficulty_screen_appears_after_first_review(
    session, user_with_token, patch_sessions
):
    user, _ = user_with_token
    await seed(session, user, "q?")

    first = make_callback("revdeck:0")
    await review.on_review_deck_callback(first)
    assert first.message.edit_text.await_args.args[0] == "q?"

    await rate_all(session, user, 5)

    second = make_callback("revdeck:0")
    await review.on_review_deck_callback(second)
    assert "Выберите сложность" in second.message.edit_text.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_card_deleted_during_session_is_skipped(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "first?", source_file="a.md")
    await seed(session, user, "second?", source_file="b.md")
    current = await start_review_session(session, user, deck_id=None)
    first_id, second_id = current.card_ids

    await seed(session, user, source_file="a.md")

    callback = make_callback(f"review:{current.session_id}:{first_id}:show")
    await review.on_review_callback(callback)

    assert callback.message.edit_text.await_args.args[0] == "second?"
    assert (await get_current_card(session, current)).id == second_id


@pytest.mark.asyncio
async def test_session_finishes_when_all_remaining_cards_deleted(
    session, user_with_token, patch_sessions
):
    user, _ = user_with_token
    await seed(session, user, "only?")
    current = await start_review_session(session, user, deck_id=None)
    card_id = current.card_ids[0]

    await seed(session, user, source_file="a.md")

    callback = make_callback(f"review:{current.session_id}:{card_id}:show")
    await review.on_review_callback(callback)

    assert "Сессия завершена" in callback.message.edit_text.await_args.args[0]
    assert current.is_active is False


@pytest.mark.asyncio
async def test_sync_api_refuses_to_empty_note_without_confirmation(
    client, session, user_with_token
):
    user, token = user_with_token
    await seed(session, user, "q?")
    headers = {"Authorization": f"Bearer {token}"}
    body = {"source_file": "a.md", "deck": None, "cards": []}

    refused = await client.post("/api/v1/sync", headers=headers, json=body)

    assert refused.status_code == 409
    assert "a.md" not in refused.json()["detail"]
    assert len((await session.execute(select(Card))).scalars().all()) == 1

    allowed = await client.post("/api/v1/sync", headers=headers, json={**body, "allow_empty": True})

    assert allowed.status_code == 200
    assert allowed.json()["deleted"] == 1


@pytest.mark.asyncio
async def test_sync_api_allows_empty_note_without_cards(client, user_with_token):
    _, token = user_with_token
    response = await client.post(
        "/api/v1/sync",
        headers={"Authorization": f"Bearer {token}"},
        json={"source_file": "empty.md", "deck": None, "cards": []},
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_existing_token_is_not_replaced_by_onboarding(
    session, user_with_token, patch_sessions
):
    user, _ = user_with_token
    original = user.token_hash

    await onboarding.show_onboarding_token(make_callback("onboarding_token"), AsyncMock(), 1001)

    assert user.token_hash == original


@pytest.mark.asyncio
async def test_onboarding_issues_token_for_new_user(session, patch_sessions):
    callback = make_callback("onboarding_token")

    await onboarding.show_onboarding_token(callback, AsyncMock(), 1001)

    user = (await session.execute(select(User))).scalar_one()
    assert user.token_hash is not None
    assert "Шаг 2/3" in callback.message.edit_text.await_args.args[0]


@pytest.mark.asyncio
async def test_new_token_requires_confirmation(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    original = user.token_hash

    ask = make_callback("menu_token")
    await settings.cmd_token(ask)
    assert user.token_hash == original
    assert "перестанет работать" in ask.message.edit_text.await_args.kwargs["text"]

    confirm = make_callback("token:confirm")
    await settings.on_token_confirm(confirm)
    assert user.token_hash != original
    assert "Новый токен" in confirm.message.edit_text.await_args.kwargs["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [
        {"text": None, "sticker": SimpleNamespace(file_id="x")},
        {"text": None, "photo": [SimpleNamespace(file_id="x")]},
    ],
)
async def test_non_text_message_in_deck_prompt_gets_a_hint(extra):
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    bot = Bot("1:a")
    await dispatcher.storage.set_state(
        StorageKey(bot_id=bot.id, chat_id=5, user_id=5),
        DeckManagementStates.waiting_for_delete_name,
    )
    sent = []

    async def capture(self, method, request_timeout=None):
        sent.append(method)
        return True

    payload = {"sticker": None} if "sticker" in extra else {"photo": None}
    if "sticker" in extra:
        payload["sticker"] = {
            "file_id": "x",
            "file_unique_id": "y",
            "type": "regular",
            "width": 1,
            "height": 1,
            "is_animated": False,
            "is_video": False,
        }
    else:
        payload["photo"] = [{"file_id": "x", "file_unique_id": "y", "width": 1, "height": 1}]
    update = Update.model_validate(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": int(datetime.now(UTC).timestamp()),
                "chat": {"id": 5, "type": "private"},
                "from": {"id": 5, "is_bot": False, "first_name": "t"},
                **payload,
            },
        }
    )

    original = Bot.__call__
    Bot.__call__ = capture
    try:
        await dispatcher.feed_update(bot, update)
    finally:
        Bot.__call__ = original
        router._parent_router = None
        await bot.session.close()

    assert "Нужен текст" in sent[0].text


@pytest.mark.asyncio
async def test_error_handler_tells_the_user():
    callback = SimpleNamespace(answer=AsyncMock())
    event = SimpleNamespace(
        exception=RuntimeError("boom"),
        update=SimpleNamespace(callback_query=callback, message=None),
    )

    assert await errors.on_error(event) is True

    assert callback.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.asyncio
async def test_deck_name_with_html_is_escaped(session, user_with_token, patch_sessions):
    message = make_message(text="A<B")
    state = AsyncMock()

    await decks.process_add_deck(message, state)

    assert escape("A<B") in message.answer.await_args_list[0].args[0]


@pytest.mark.asyncio
async def test_card_question_with_html_is_escaped(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "x<y?")
    message = make_message(text="x<y?")

    await decks.process_edit_card_deck(message, AsyncMock())

    assert escape("x<y?") in message.answer.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_long_card_is_sent_as_rich_message():
    message = make_message()
    text = "слово " * 1000

    await send_card_content(message, text, reply_markup="kb")

    message.answer_rich.assert_awaited_once()
    message.answer.assert_not_awaited()


@pytest.mark.asyncio
async def test_very_long_card_is_cut_for_plain_fallback():
    message = make_message()
    message.answer_rich = AsyncMock(
        side_effect=TelegramBadRequest(method=AsyncMock(), message="too long")
    )

    await send_card_content(message, "x" * 200_000)

    assert len(message.answer.await_args.args[0]) <= TELEGRAM_TEXT_LIMIT


def test_notification_query_requires_cards_to_review():
    query = notification_service.users_to_notify_query("Europe/Moscow")
    sql = str(query.compile(dialect=postgresql.dialect()))

    assert "EXISTS" in sql
    assert "progress.next_review" in sql
    assert "progress.last_reviewed_at IS NULL" in sql


@pytest.mark.asyncio
async def test_first_sync_notice_uses_correct_plural():
    bot = SimpleNamespace(send_message=AsyncMock())

    await notification_service.notify_first_sync(bot, 1, 1)
    assert "1 карточку" in bot.send_message.await_args.args[1]

    await notification_service.notify_first_sync(bot, 1, 3)
    assert "3 карточки" in bot.send_message.await_args.args[1]

    await notification_service.notify_first_sync(bot, 1, 12)
    assert "12 карточек" in bot.send_message.await_args.args[1]
