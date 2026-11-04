from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.bot.handlers import pro
from app.config import Settings, settings
from app.main import app
from app.models.card import Card
from app.models.payment import Payment
from app.schemas.sync import SyncCardIn
from app.services.pro_service import (
    PRO_INVOICE_PAYLOAD,
    PRO_SUBSCRIPTION_SECONDS,
    STARS_CURRENCY,
    CardLimitExceeded,
    active_pro_until,
    has_pro,
    record_payment,
    refund_payment,
)
from app.services.sync_service import sync_cards
from pydantic import ValidationError
from sqlalchemy import func, select


def in_days(days: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


def cards_for(*questions: str) -> list[SyncCardIn]:
    return [SyncCardIn(question=q, answer="a", source_file="a.md") for q in questions]


async def sync(session, user, source_file: str, *questions: str):
    return await sync_cards(
        session, user, source_file=source_file, deck=None, cards=cards_for(*questions)
    )


async def count_cards(session, user) -> int:
    result = await session.execute(select(func.count(Card.id)).where(Card.user_id == user.id))
    return result.scalar_one()


@pytest.fixture
def patch_session(monkeypatch, session):
    class SessionContext:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(pro, "AsyncSessionLocal", SessionContext)


def test_free_access_ids_are_parsed():
    config = Settings(_env_file=None, free_access_telegram_ids=" 1001, 1002 ,,")
    assert config.free_access_ids == {1001, 1002}
    assert Settings(_env_file=None, free_access_telegram_ids="").free_access_ids == set()


def test_free_access_ids_reject_invalid_value():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, free_access_telegram_ids="1001,@username")


@pytest.mark.asyncio
async def test_has_pro_depends_on_expiry_and_free_list(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    assert not has_pro(user)

    user.pro_until = in_days(-1)
    assert not has_pro(user)
    assert active_pro_until(user) is None

    user.pro_until = in_days(1)
    assert has_pro(user)

    user.pro_until = None
    monkeypatch.setattr(settings, "free_access_telegram_ids", str(user.telegram_id))
    assert has_pro(user)


@pytest.mark.asyncio
async def test_sync_allows_exactly_limit_and_rejects_more(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    monkeypatch.setattr(settings, "free_card_limit", 2)

    await sync(session, user, "a.md", "q1?", "q2?")
    assert await count_cards(session, user) == 2

    with pytest.raises(CardLimitExceeded) as exc_info:
        await sync(session, user, "b.md", "q3?")
    assert (exc_info.value.limit, exc_info.value.total) == (2, 3)
    await session.rollback()
    await session.refresh(user)
    assert await count_cards(session, user) == 2


@pytest.mark.asyncio
async def test_sync_over_limit_user_can_edit_and_delete(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    await sync(session, user, "a.md", "q1?", "q2?", "q3?")
    monkeypatch.setattr(settings, "free_card_limit", 1)

    result = await sync(session, user, "a.md", "q1?", "q2?")

    assert (result.updated, result.deleted) == (2, 1)
    assert await count_cards(session, user) == 2


@pytest.mark.asyncio
async def test_sync_replacing_cards_counts_final_total(session, user_with_token, monkeypatch):
    user, _ = user_with_token
    monkeypatch.setattr(settings, "free_card_limit", 2)
    await sync(session, user, "a.md", "q1?", "q2?")

    result = await sync(session, user, "a.md", "q1?", "new?")

    assert (result.added, result.deleted) == (1, 1)
    assert await count_cards(session, user) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["paid", "free_list"])
async def test_sync_has_no_limit_with_pro(session, user_with_token, monkeypatch, access):
    user, _ = user_with_token
    monkeypatch.setattr(settings, "free_card_limit", 1)
    if access == "paid":
        user.pro_until = in_days(5)
    else:
        monkeypatch.setattr(settings, "free_access_telegram_ids", str(user.telegram_id))

    await sync(session, user, "a.md", "q1?", "q2?", "q3?")

    assert await count_cards(session, user) == 3


@pytest.mark.asyncio
async def test_sync_api_returns_402_and_notifies_user(
    client, session, user_with_token, monkeypatch
):
    user, token = user_with_token
    monkeypatch.setattr(settings, "free_card_limit", 1)
    bot = SimpleNamespace(send_message=AsyncMock())
    monkeypatch.setattr(app.state, "bot", bot, raising=False)

    response = await client.post(
        "/api/v1/sync",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "source_file": "a.md",
            "deck": None,
            "cards": [
                {"question": "q1?", "answer": "a", "source_file": "a.md"},
                {"question": "q2?", "answer": "a", "source_file": "a.md"},
            ],
        },
    )

    assert response.status_code == 402
    assert "лимит" in response.json()["detail"]
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == user.telegram_id
    assert await count_cards(session, user) == 0


@pytest.mark.asyncio
async def test_record_payment_is_idempotent_and_extends(session, user_with_token):
    user, _ = user_with_token
    first = in_days(30)
    second = in_days(60)

    assert await record_payment(
        session, user, charge_id="c1", amount_stars=149, expires_at=first, is_recurring=True
    )
    assert not await record_payment(
        session, user, charge_id="c1", amount_stars=149, expires_at=second, is_recurring=True
    )
    assert active_pro_until(user) == first

    assert await record_payment(
        session, user, charge_id="c2", amount_stars=149, expires_at=second, is_recurring=True
    )
    assert active_pro_until(user) == second


@pytest.mark.asyncio
async def test_refund_recalculates_pro(session, user_with_token):
    user, _ = user_with_token
    first = in_days(30)
    await record_payment(
        session, user, charge_id="c1", amount_stars=149, expires_at=first, is_recurring=True
    )
    await record_payment(
        session, user, charge_id="c2", amount_stars=149, expires_at=in_days(60), is_recurring=True
    )

    assert await refund_payment(session, user, "c2")
    assert active_pro_until(user).replace(tzinfo=UTC) == first

    assert await refund_payment(session, user, "c1")
    assert not has_pro(user)
    assert not await refund_payment(session, user, "unknown")


@pytest.mark.asyncio
async def test_pro_screen_offers_subscription(session, user_with_token, patch_session):
    user, _ = user_with_token
    bot = SimpleNamespace(create_invoice_link=AsyncMock(return_value="https://t.me/$invoice"))
    message = SimpleNamespace(from_user=SimpleNamespace(id=user.telegram_id), answer=AsyncMock())

    await pro.cmd_pro(message, bot)

    kwargs = bot.create_invoice_link.await_args.kwargs
    assert kwargs["currency"] == STARS_CURRENCY
    assert kwargs["subscription_period"] == PRO_SUBSCRIPTION_SECONDS
    assert kwargs["prices"][0].amount == settings.pro_price_stars
    keyboard = message.answer.await_args.kwargs["reply_markup"].inline_keyboard
    assert keyboard[0][0].url == "https://t.me/$invoice"


@pytest.mark.asyncio
async def test_pro_screen_for_free_list_has_no_invoice(
    session, user_with_token, patch_session, monkeypatch
):
    user, _ = user_with_token
    monkeypatch.setattr(settings, "free_access_telegram_ids", str(user.telegram_id))
    bot = SimpleNamespace(create_invoice_link=AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=user.telegram_id), answer=AsyncMock())

    await pro.cmd_pro(message, bot)

    bot.create_invoice_link.assert_not_awaited()
    assert "бесплатный доступ" in message.answer.await_args.args[0]
    assert str(user.telegram_id) in message.answer.await_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["none", "paid", "free_list"])
async def test_pro_screen_always_links_terms(session, user_with_token, monkeypatch, status):
    user, _ = user_with_token
    if status == "paid":
        user.pro_until = in_days(5)
    elif status == "free_list":
        monkeypatch.setattr(settings, "free_access_telegram_ids", str(user.telegram_id))

    assert "/terms" in pro._pro_text(user)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "currency", "amount", "expected"),
    [
        (PRO_INVOICE_PAYLOAD, STARS_CURRENCY, None, True),
        ("other", STARS_CURRENCY, None, False),
        (PRO_INVOICE_PAYLOAD, "USD", None, False),
        (PRO_INVOICE_PAYLOAD, STARS_CURRENCY, 1, False),
    ],
)
async def test_pre_checkout_validation(payload, currency, amount, expected):
    query = SimpleNamespace(
        invoice_payload=payload,
        currency=currency,
        total_amount=settings.pro_price_stars if amount is None else amount,
        from_user=SimpleNamespace(id=1),
        answer=AsyncMock(),
    )

    await pro.process_pre_checkout(query)

    assert query.answer.await_args.kwargs["ok"] is expected


@pytest.mark.asyncio
async def test_successful_payment_activates_pro_once(session, user_with_token, patch_session):
    user, _ = user_with_token
    expires_at = int(in_days(30).timestamp())
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id),
        successful_payment=SimpleNamespace(
            invoice_payload=PRO_INVOICE_PAYLOAD,
            currency=STARS_CURRENCY,
            total_amount=149,
            telegram_payment_charge_id="charge",
            subscription_expiration_date=expires_at,
            is_recurring=True,
        ),
        answer=AsyncMock(),
    )

    await pro.process_successful_payment(message)
    await pro.process_successful_payment(message)

    assert int(active_pro_until(user).timestamp()) == expires_at
    message.answer.assert_awaited_once()
    result = await session.execute(select(func.count(Payment.id)))
    assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_refunded_payment_removes_pro(session, user_with_token, patch_session):
    user, _ = user_with_token
    await record_payment(
        session,
        user,
        charge_id="charge",
        amount_stars=149,
        expires_at=in_days(30),
        is_recurring=True,
    )
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=user.telegram_id),
        refunded_payment=SimpleNamespace(telegram_payment_charge_id="charge"),
        answer=AsyncMock(),
    )

    await pro.process_refunded_payment(message)

    assert not has_pro(user)
    message.answer.assert_awaited_once()
