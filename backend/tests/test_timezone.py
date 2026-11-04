from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from app.bot.handlers import errors
from app.bot.handlers import settings as settings_handler
from app.bot.handlers.utils import SettingsStates
from app.config import settings
from app.models.progress import Progress
from app.models.user import User
from app.schemas.sync import SyncCardIn
from app.services import clock, notification_service
from app.services.review_service import (
    get_stats,
    get_today_counts,
    rate_current_card,
    start_review_session,
)
from app.services.sync_service import sync_cards
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

TOKYO = "Asia/Tokyo"
HONOLULU = "Pacific/Honolulu"
FIXED_NOW = datetime(2026, 7, 26, 23, 0, tzinfo=ZoneInfo("UTC"))  # In Tokyo it is already the 27th


class SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def patch_sessions(monkeypatch, session):
    monkeypatch.setattr(settings_handler, "AsyncSessionLocal", lambda: SessionContext(session))
    monkeypatch.setattr(notification_service, "AsyncSessionLocal", lambda: SessionContext(session))


def make_callback(user, data):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id),
        data=data,
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )


def make_message(user, text):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id), text=text, answer=AsyncMock()
    )


async def seed(session, user, *questions):
    await sync_cards(
        session,
        user,
        source_file="a.md",
        deck=None,
        cards=[SyncCardIn(question=q, answer="a") for q in questions],
    )


def test_each_timezone_gets_its_own_date():
    assert clock.current_date(TOKYO) == datetime.now(ZoneInfo(TOKYO)).date()
    assert clock.current_date(HONOLULU) == datetime.now(ZoneInfo(HONOLULU)).date()


def test_user_without_timezone_uses_application_default(monkeypatch):
    monkeypatch.setattr(settings, "app_timezone", TOKYO)
    assert clock.current_date(None) == datetime.now(ZoneInfo(TOKYO)).date()


def test_is_valid_timezone():
    assert clock.is_valid_timezone(TOKYO)
    assert not clock.is_valid_timezone("Mars/Olympus")
    assert not clock.is_valid_timezone("../../etc/passwd")


@pytest.mark.parametrize(
    ("timezone", "expected"),
    [("Asia/Tokyo", "UTC+9"), ("Asia/Kolkata", "UTC+5:30"), ("Pacific/Honolulu", "UTC-10")],
)
def test_utc_offset_label(timezone, expected):
    assert clock.utc_offset_label(timezone) == expected


@pytest.mark.asyncio
async def test_new_card_is_due_on_users_local_date(session, user_with_token):
    user, _ = user_with_token
    user.timezone = TOKYO
    await session.commit()

    with patch("app.services.clock.datetime") as fake:
        fake.now.side_effect = lambda tz=None: FIXED_NOW.astimezone(tz)
        await seed(session, user, "q?")

    progress = (await session.execute(select(Progress))).scalar_one()
    assert progress.next_review == date(2026, 7, 27)


@pytest.mark.asyncio
async def test_rating_schedules_from_users_local_date(session, user_with_token):
    user, _ = user_with_token
    user.timezone = TOKYO
    await session.commit()
    await seed(session, user, "q?")
    current = await start_review_session(session, user, deck_id=None)

    with patch("app.services.clock.datetime") as fake:
        fake.now.side_effect = lambda tz=None: FIXED_NOW.astimezone(tz)
        await rate_current_card(session, current, current.card_ids[0], 5)

    progress = (await session.execute(select(Progress))).scalar_one()
    assert progress.next_review == date(2026, 7, 31)  # 27th plus 4 days for an easy new card


@pytest.mark.asyncio
async def test_due_card_depends_on_users_date(session, user_with_token):
    user, _ = user_with_token
    await seed(session, user, "q?")
    current = await start_review_session(session, user, deck_id=None)
    await rate_current_card(session, current, current.card_ids[0], 5)
    progress = (await session.execute(select(Progress))).scalar_one()
    progress.next_review = date(2026, 7, 27)
    user.timezone = HONOLULU
    await session.commit()

    with patch("app.services.clock.datetime") as fake:
        fake.now.side_effect = lambda tz=None: FIXED_NOW.astimezone(tz)
        fake.combine = datetime.combine
        assert await get_today_counts(session, user) == (0, 0)  # It is still the 26th in Honolulu

        user.timezone = TOKYO
        assert await get_today_counts(session, user) == (1, 0)
        assert (await get_stats(session, user))["due"] == 1


@pytest.mark.asyncio
async def test_choosing_timezone_by_button(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    callback = make_callback(user, f"tz:{TOKYO}")

    await settings_handler.on_timezone_chosen(callback, AsyncMock())

    assert user.timezone == TOKYO
    assert "UTC+9" in callback.message.edit_text.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_invalid_timezone_button_is_rejected(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    callback = make_callback(user, "tz:Mars/Olympus")

    await settings_handler.on_timezone_chosen(callback, AsyncMock())

    assert user.timezone is None
    assert callback.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.asyncio
async def test_typing_timezone_name(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    state = AsyncMock()

    await settings_handler.process_timezone_text(make_message(user, " Asia/Tbilisi "), state)

    assert user.timezone == "Asia/Tbilisi"
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_typing_wrong_timezone_keeps_waiting(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    state = AsyncMock()
    message = make_message(user, "<Москва>")

    await settings_handler.process_timezone_text(message, state)

    assert user.timezone is None
    state.clear.assert_not_awaited()
    assert "&lt;Москва&gt;" in message.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_non_text_while_waiting_for_timezone_gets_a_hint():
    state = AsyncMock()
    state.get_state.return_value = SettingsStates.waiting_for_timezone.state
    message = SimpleNamespace(answer=AsyncMock())

    await errors.on_unknown_message(message, state)

    assert "Нужен текст" in message.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_settings_shows_current_timezone(session, user_with_token, patch_sessions):
    user, _ = user_with_token
    user.timezone = TOKYO
    await session.commit()
    callback = make_callback(user, "settings")

    await settings_handler.settings_menu(callback)

    kwargs = callback.message.edit_text.await_args.kwargs
    assert f"{TOKYO} (UTC+9)" in kwargs["text"]
    found = [b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert "menu_timezone" in found


def test_reminder_query_uses_timezone_of_group():
    sql = notification_service.users_to_notify_query(TOKYO).compile(dialect=postgresql.dialect())
    assert "coalesce(users.timezone" in str(sql)
    assert TOKYO in sql.params.values()


@pytest.mark.asyncio
async def test_reminders_go_only_to_zones_at_reminder_hour(monkeypatch):
    moscow_rows = MagicMock()
    moscow_rows.__iter__ = lambda self: iter([SimpleNamespace(telegram_id=1, delta_hours=30.0)])
    timezones = MagicMock()
    timezones.scalars.return_value = [None, TOKYO]
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[timezones, moscow_rows])
    monkeypatch.setattr(notification_service, "AsyncSessionLocal", lambda: SessionContext(session))
    monkeypatch.setattr(settings, "app_timezone", "Europe/Moscow")

    now = {"Europe/Moscow": 12, TOKYO: 18}
    monkeypatch.setattr(
        notification_service,
        "local_now",
        lambda timezone=None: SimpleNamespace(hour=now[timezone]),
    )

    assert await notification_service.get_users_to_notify() == {1: 30}
    assert session.execute.await_count == 2


def test_user_model_has_no_timezone_by_default():
    assert User(telegram_id=1).timezone is None
