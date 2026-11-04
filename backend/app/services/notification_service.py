import logging
from datetime import timedelta
from html import escape

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import extract, func, or_, select, update

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.card import Card
from app.models.progress import Progress
from app.models.review_session import ReviewSession
from app.models.user import User
from app.services.clock import current_date, local_now

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

logging.getLogger("apscheduler").setLevel(logging.DEBUG)

logger = logging.getLogger(__name__)


REMINDER_HOUR = 12


def users_to_notify_query(timezone: str):
    has_cards_to_review = (
        select(Card.id)
        .join(Progress, Progress.card_id == Card.id)
        .where(
            Card.user_id == User.id,
            or_(
                Progress.next_review <= current_date(timezone), Progress.last_reviewed_at.is_(None)
            ),
        )
        .exists()
    )
    return (
        select(
            User.telegram_id.label("telegram_id"),
            (
                extract(
                    "epoch",
                    func.now() - func.coalesce(func.max(ReviewSession.created_at), User.created_at),
                )
                / 3600
            ).label("delta_hours"),
        )
        .select_from(User)
        .outerjoin(ReviewSession, User.id == ReviewSession.user_id)
        .where(
            User.allow_notifications,
            has_cards_to_review,
            func.coalesce(User.timezone, settings.app_timezone) == timezone,
        )
        .group_by(User.id, User.telegram_id)
        .having(
            func.now() - func.coalesce(func.max(ReviewSession.created_at), User.created_at)
            > timedelta(hours=24)
        )
    )


async def get_users_to_notify() -> dict[int, int]:
    """Users whose local time is the reminder hour; the job runs every hour."""
    users: dict[int, int] = {}
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User.timezone).where(User.allow_notifications).distinct()
        )
        timezones = {timezone or settings.app_timezone for timezone in result.scalars()}
        for timezone in timezones:
            if local_now(timezone).hour != REMINDER_HOUR:
                continue
            rows = await session.execute(users_to_notify_query(timezone))
            users.update({row.telegram_id: int(row.delta_hours) for row in rows})
    return users


async def send_notifications(bot: Bot):
    users = await get_users_to_notify()

    for telegram_id, delta_hours in users.items():
        try:
            await bot.send_message(
                telegram_id,
                text=f"Вы не повторяли карточки {delta_hours} ч., пора учиться!",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="▶️ Начать повторение", callback_data="revall")],
                        [
                            InlineKeyboardButton(
                                text="Отключить уведомления", callback_data="disable_notifications"
                            )
                        ],
                    ]
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning("Failed to send reminder to telegram_id=%s: %s", telegram_id, e)


# --- УВЕДОМЛЕНИЕ О ЛИМИТЕ КАРТОЧЕК ---
async def notify_card_limit(bot: Bot, telegram_id: int, limit: int) -> None:
    """Сообщает, что заметка не отправлена из-за лимита бесплатного тарифа."""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Подробнее о Pro", callback_data="menu_pro")]
        ]
    )
    try:
        await bot.send_message(
            telegram_id,
            f"Заметка не отправлена: на бесплатном тарифе можно хранить до {limit} карточек. "
            "Уже добавленные карточки остаются доступны для повторения.",
            reply_markup=keyboard,
        )
    except Exception as e:
        logger.warning("Failed to send card limit notice to telegram_id=%s: %s", telegram_id, e)


def _cards_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "карточку"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "карточки"
    return "карточек"


# --- УВЕДОМЛЕНИЕ О ПЕРВОМ SYNC ---
async def notify_first_sync(
    bot: Bot, telegram_id: int, cards_count: int, deck_name: str | None = None
):
    """Отправляет поздравление после первого успешного sync."""
    deck_text = f" в колоде «{escape(deck_name)}»" if deck_name else ""
    text = (
        f"🎉 <b>Отлично! Получено {cards_count} {_cards_word(cards_count)}{deck_text}.</b>\n\n"
        "Ваша первая синхронизация прошла успешно. Теперь вы можете начать повторение."
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Начать повторение", callback_data="menu_review")],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="back_to_main")],
        ]
    )

    try:
        await bot.send_message(telegram_id, text, reply_markup=keyboard, parse_mode="HTML")
        logger.info(
            "First sync notification sent to telegram_id=%s cards=%s", telegram_id, cards_count
        )
    except Exception as e:
        logger.warning(
            "Failed to send first sync notification to telegram_id=%s: %s", telegram_id, e
        )


def start_scheduler(bot: Bot):
    scheduler = AsyncIOScheduler()
    scheduler.add_job(send_notifications, "cron", minute="00", timezone="UTC", args=[bot])
    scheduler.start()


async def get_allow_notifications(telegram_id: int) -> bool:
    async with AsyncSessionLocal() as session:
        query = select(User.allow_notifications).where(User.telegram_id == telegram_id)
        result = await session.execute(query)
        val = result.scalar_one_or_none()
        return True if val is None else val


async def set_notifications_permission(telegram_id: int, allow: bool):
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(User).where(User.telegram_id == telegram_id).values(allow_notifications=allow)
        )
        await session.commit()
