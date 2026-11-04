from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from app.bot.handlers import review, utils
from app.bot.keyboards import rate_keyboard
from app.config import Settings, settings
from app.models.card import Card
from app.models.progress import Progress
from app.schemas.sync import SyncCardIn
from app.services import clock
from app.services.review_service import (
    ALL_DECKS,
    rate_current_card,
    start_review_session,
)
from app.services.sync_service import sync_cards
from pydantic import ValidationError
from sqlalchemy import select


class SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


def card_in(question, answer="a"):
    return SyncCardIn(question=question, answer=answer)


async def sync(session, user, *cards, source_file="a.md", deck=None):
    return await sync_cards(session, user, source_file=source_file, deck=deck, cards=list(cards))


async def progress_of(session, question):
    result = await session.execute(
        select(Progress).join(Card, Card.id == Progress.card_id).where(Card.question == question)
    )
    return result.scalar_one_or_none()


async def review_all(session, user, q=5):
    current = await start_review_session(session, user, deck_id=None)
    for card_id in list(current.card_ids):
        await rate_current_card(session, current, card_id, q)


@pytest.mark.asyncio
async def test_fixing_a_typo_keeps_progress(session, user_with_token):
    user, _ = user_with_token
    await sync(session, user, card_in("Что такое фотосинтез в растениях?", "Процесс"))
    await review_all(session, user)

    result = await sync(session, user, card_in("Что такое фотосинтез у растений?", "Процесс"))

    assert (result.added, result.updated, result.deleted) == (0, 1, 0)
    progress = await progress_of(session, "Что такое фотосинтез у растений?")
    assert progress.repetition == 1
    assert progress.last_reviewed_at is not None


@pytest.mark.asyncio
async def test_rewording_with_same_answer_keeps_progress(session, user_with_token):
    user, _ = user_with_token
    await sync(session, user, card_in("Какая столица Франции?", "Париж"))
    await review_all(session, user)

    result = await sync(session, user, card_in("Назови столицу Франции?", "Париж"))

    assert result.updated == 1
    assert (await progress_of(session, "Назови столицу Франции?")).repetition == 1


@pytest.mark.asyncio
async def test_different_question_is_a_new_card(session, user_with_token):
    user, _ = user_with_token
    await sync(session, user, card_in("Какая столица Франции?", "Париж"))
    await review_all(session, user)

    result = await sync(session, user, card_in("Сколько планет в Солнечной системе?", "Восемь"))

    assert (result.added, result.updated, result.deleted) == (1, 0, 1)
    assert (await progress_of(session, "Сколько планет в Солнечной системе?")).repetition == 0
    assert await progress_of(session, "Какая столица Франции?") is None


@pytest.mark.asyncio
async def test_each_old_card_is_renamed_once(session, user_with_token):
    user, _ = user_with_token
    await sync(session, user, card_in("Что такое фотосинтез в растениях?"))

    result = await sync(
        session,
        user,
        card_in("Что такое фотосинтез у растений?"),
        card_in("Что такое фотосинтез на растениях?"),
    )

    assert (result.added, result.updated, result.deleted) == (1, 1, 0)


@pytest.mark.asyncio
async def test_rename_is_allowed_at_the_card_limit(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    monkeypatch.setattr(settings, "free_card_limit", 1)
    await sync(session, user, card_in("Что такое фотосинтез в растениях?"))

    result = await sync(session, user, card_in("Что такое фотосинтез у растений?"))

    assert result.updated == 1


def test_current_date_uses_application_timezone(monkeypatch):
    monkeypatch.setattr(settings, "app_timezone", "Asia/Tokyo")
    assert clock.current_date() == datetime.now(ZoneInfo("Asia/Tokyo")).date()

    monkeypatch.setattr(settings, "app_timezone", "Pacific/Pago_Pago")
    assert clock.current_date() == datetime.now(ZoneInfo("Pacific/Pago_Pago")).date()


def test_start_of_day_is_in_application_timezone(monkeypatch):
    monkeypatch.setattr(settings, "app_timezone", "Europe/Moscow")
    start = clock.start_of_current_day()
    assert (start.hour, start.minute) == (0, 0)
    assert start.utcoffset().total_seconds() == 3 * 3600
    assert start <= datetime.now(UTC)


def test_invalid_timezone_is_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_timezone="Mars/Olympus")


@pytest.mark.asyncio
async def test_all_decks_review_includes_every_deck(session, user_with_token):
    from app.services.deck_service import create_deck

    user, _ = user_with_token
    await create_deck(session, user, "Матан")
    await sync(session, user, card_in("math?"), source_file="a.md", deck="Матан")
    await sync(session, user, card_in("loose?"), source_file="b.md")

    current = await start_review_session(session, user, deck_id=ALL_DECKS)

    assert len(current.card_ids) == 2


@pytest.mark.asyncio
async def test_reminder_button_starts_review_at_once(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    monkeypatch.setattr(utils, "AsyncSessionLocal", lambda: SessionContext(session))
    await sync(session, user, card_in("q?"))
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id),
        data="revall",
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )

    await review.on_review_all_callback(callback)

    assert callback.message.edit_text.await_args.args[0] == "q?"


def test_rate_buttons_show_next_interval():
    progress = SimpleNamespace(interval=6, ease_factor=2.5, repetition=2)

    keyboard = rate_keyboard("s", 1, progress)

    labels = [row[0].text for row in keyboard.inline_keyboard[:4]]
    assert labels == [
        "Не вспомнил · 1 дн.",
        "Сложно · 2 дн.",
        "Средне · 7 дн.",
        "Легко · 15 дн.",
    ]
    assert keyboard.inline_keyboard[0][0].callback_data == "review:s:1:rate:1"


def test_rate_buttons_work_without_progress():
    labels = [row[0].text for row in rate_keyboard("s", 1).inline_keyboard[:4]]
    assert labels == ["Не вспомнил", "Сложно", "Средне", "Легко"]


@pytest.mark.asyncio
async def test_hard_card_comes_back_when_due_in_full_review(session, user_with_token):
    user, _ = user_with_token
    await sync(session, user, card_in("q?"))
    await review_all(session, user, q=2)
    progress = await progress_of(session, "q?")
    assert (progress.q, progress.repetition) == (2, 1)

    assert await start_review_session(session, user, deck_id=None) is None

    progress.next_review = clock.current_date()
    await session.commit()

    assert await start_review_session(session, user, deck_id=None) is not None
    assert await start_review_session(session, user, deck_id=None, difficulty=2) is None
