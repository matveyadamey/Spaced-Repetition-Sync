from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.bot.handlers import settings as settings_handler
from app.bot.handlers import utils
from app.bot.keyboards import main_menu_kb
from app.config import settings
from app.models.progress import Progress
from app.schemas.sync import SyncCardIn
from app.services.clock import current_date
from app.services.review_service import (
    get_today_counts,
    rate_current_card,
    start_review_session,
)
from app.services.sync_service import sync_cards
from sqlalchemy import select


class SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def patch_sessions(monkeypatch, session):
    monkeypatch.setattr(utils, "AsyncSessionLocal", lambda: SessionContext(session))


def make_callback(user):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id),
        message=SimpleNamespace(edit_text=AsyncMock(), edit_caption=AsyncMock()),
        answer=AsyncMock(),
    )


def callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


async def seed(session, user, *questions):
    await sync_cards(
        session,
        user,
        source_file="a.md",
        deck=None,
        cards=[SyncCardIn(question=q, answer="a") for q in questions],
    )


async def review_everything(session, user):
    current = await start_review_session(session, user, deck_id=None)
    for card_id in list(current.card_ids):
        await rate_current_card(session, current, card_id, 5)


def test_review_button_comes_first():
    assert callbacks(main_menu_kb()) == [
        "revall",
        "menu_decks",
        "menu_stats",
        "menu_pro",
        "settings",
    ]
    assert "revall" not in callbacks(main_menu_kb(can_review=False))


@pytest.mark.asyncio
async def test_menu_shows_cards_for_today(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "a?", "b?", "c?")

    callback = make_callback(user)
    await utils.show_main_menu(callback)

    text = callback.message.edit_text.await_args.args[0]
    assert "Сегодня 3 карточки" in text
    assert "Новых: 3" in text
    assert callbacks(callback.message.edit_text.await_args.kwargs["reply_markup"])[0] == "revall"


@pytest.mark.asyncio
async def test_menu_counts_due_and_new_separately(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "a?")
    await review_everything(session, user)
    progress = (await session.execute(select(Progress))).scalar_one()
    progress.next_review = current_date()
    await session.commit()
    await sync_cards(
        session,
        user,
        source_file="b.md",
        deck=None,
        cards=[SyncCardIn(question="new?", answer="z")],
    )

    assert await get_today_counts(session, user) == (2, 1)


@pytest.mark.asyncio
async def test_new_cards_count_respects_session_limit(session, user_with_token, monkeypatch):
    monkeypatch.setattr(settings, "max_new_cards_per_session", 2)
    user, _ = user_with_token
    await seed(session, user, "a?", "b?", "c?")

    assert await get_today_counts(session, user) == (2, 2)


@pytest.mark.asyncio
async def test_menu_when_everything_is_reviewed(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    await seed(session, user, "a?")
    await review_everything(session, user)

    callback = make_callback(user)
    await utils.show_main_menu(callback)

    assert "На сегодня всё" in callback.message.edit_text.await_args.args[0]
    assert "revall" not in callbacks(callback.message.edit_text.await_args.kwargs["reply_markup"])


@pytest.mark.asyncio
async def test_menu_without_cards_explains_next_step(session, user_with_token, patch_sessions):
    user, _ = user_with_token

    callback = make_callback(user)
    await utils.show_main_menu(callback)

    assert "Карточек пока нет" in callback.message.edit_text.await_args.args[0]


@pytest.mark.asyncio
async def test_rare_actions_moved_to_settings(monkeypatch):
    monkeypatch.setattr(settings_handler, "get_allow_notifications", AsyncMock(return_value=True))
    monkeypatch.setattr(settings_handler, "AsyncSessionLocal", lambda: SessionContext(AsyncMock()))
    monkeypatch.setattr(
        settings_handler,
        "get_or_create_user",
        AsyncMock(return_value=SimpleNamespace(timezone=None)),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=1),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await settings_handler.settings_menu(callback)

    found = callbacks(callback.message.edit_text.await_args.kwargs["reply_markup"])
    assert {"menu_install", "menu_token", "menu_reset", "back_to_main"} <= set(found)
    assert not {"menu_install", "menu_token", "menu_reset"} & set(callbacks(main_menu_kb()))
