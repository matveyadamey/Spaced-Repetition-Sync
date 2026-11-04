"""Pro access: free-access list, paid subscription state and payment records."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.payment import Payment
from app.models.user import User

PRO_INVOICE_PAYLOAD = "pro_30d"
PRO_SUBSCRIPTION_SECONDS = 2592000  # Bot API allows only 30 days for Stars subscriptions
STARS_CURRENCY = "XTR"


class CardLimitExceeded(Exception):
    def __init__(self, limit: int, total: int) -> None:
        super().__init__(f"Card limit exceeded: {total} > {limit}")
        self.limit = limit
        self.total = total


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def has_free_access(user: User) -> bool:
    return user.telegram_id in settings.free_access_ids


def active_pro_until(user: User) -> datetime | None:
    """Return the paid Pro expiry date, or None if there is no active subscription."""
    if user.pro_until is None:
        return None
    until = _as_utc(user.pro_until)
    return until if until > datetime.now(UTC) else None


def has_pro(user: User) -> bool:
    return has_free_access(user) or active_pro_until(user) is not None


async def record_payment(
    session: AsyncSession,
    user: User,
    *,
    charge_id: str,
    amount_stars: int,
    expires_at: datetime,
    is_recurring: bool,
) -> bool:
    """Save a payment and extend Pro. Returns False if this charge is already recorded."""
    result = await session.execute(
        select(Payment.id).where(Payment.telegram_payment_charge_id == charge_id)
    )
    if result.scalar_one_or_none() is not None:
        return False

    session.add(
        Payment(
            user_id=user.id,
            telegram_payment_charge_id=charge_id,
            amount_stars=amount_stars,
            is_recurring=is_recurring,
            expires_at=expires_at,
        )
    )
    current = active_pro_until(user)
    user.pro_until = max(current, expires_at) if current else expires_at
    await session.commit()
    return True


async def refund_payment(session: AsyncSession, user: User, charge_id: str) -> bool:
    """Mark a payment as refunded and recalculate Pro. Returns False for an unknown charge."""
    result = await session.execute(
        select(Payment).where(
            Payment.telegram_payment_charge_id == charge_id, Payment.user_id == user.id
        )
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        return False

    payment.refunded_at = datetime.now(UTC)
    await session.flush()
    result = await session.execute(
        select(func.max(Payment.expires_at)).where(
            Payment.user_id == user.id, Payment.refunded_at.is_(None)
        )
    )
    user.pro_until = result.scalar_one_or_none()
    await session.commit()
    return True
