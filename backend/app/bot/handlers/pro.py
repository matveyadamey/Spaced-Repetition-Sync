# подписка Pro: экран тарифа, оплата в Telegram Stars, поддержка

import logging
from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from app.bot.keyboards import pro_menu_kb
from app.config import settings
from app.database import AsyncSessionLocal
from app.models.user import User
from app.services.pro_service import (
    PRO_INVOICE_PAYLOAD,
    PRO_SUBSCRIPTION_SECONDS,
    STARS_CURRENCY,
    active_pro_until,
    has_free_access,
    record_payment,
    refund_payment,
)
from app.services.review_service import get_or_create_user

logger = logging.getLogger(__name__)
router = Router()


def _pro_text(user: User) -> str:
    id_line = f"\n\nВаш Telegram ID: <code>{user.telegram_id}</code>"
    if has_free_access(user):
        return "⭐ <b>Pro</b>\n\nУ вас бесплатный доступ к Pro: лимита на карточки нет." + id_line

    until = active_pro_until(user)
    if until is not None:
        return (
            f"⭐ <b>Pro активен до {until:%d.%m.%Y}</b>\n\n"
            "Лимита на карточки нет. Подписка продлевается автоматически каждые 30 дней, "
            "отменить её можно в настройках Telegram, в разделе со звёздами." + id_line
        )

    return (
        "⭐ <b>Pro</b>\n\n"
        f"Бесплатно: повторение, напоминания, формулы, экспорт и до {settings.free_card_limit} "
        "карточек.\n"
        "Pro: без лимита на карточки.\n\n"
        f"Цена: {settings.pro_price_stars} ⭐ за 30 дней, подписка продлевается автоматически. "
        "Условия: /terms" + id_line
    )


async def _pro_keyboard(bot: Bot, user: User):
    if has_free_access(user) or active_pro_until(user) is not None:
        return pro_menu_kb()
    # Подписку можно оформить только по ссылке: sendInvoice не принимает subscription_period.
    invoice_link = await bot.create_invoice_link(
        title="Spaced Repetition Pro",
        description="Без лимита на карточки. Подписка на 30 дней с автопродлением.",
        payload=PRO_INVOICE_PAYLOAD,
        currency=STARS_CURRENCY,
        prices=[LabeledPrice(label="Pro на 30 дней", amount=settings.pro_price_stars)],
        subscription_period=PRO_SUBSCRIPTION_SECONDS,
    )
    return pro_menu_kb(invoice_link, settings.pro_price_stars)


@router.message(Command("pro"))
async def cmd_pro(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id)
    await message.answer(
        _pro_text(user), reply_markup=await _pro_keyboard(bot, user), parse_mode="HTML"
    )


@router.callback_query(F.data == "menu_pro")
async def show_pro(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user.id)
    await callback.message.edit_text(
        _pro_text(user), reply_markup=await _pro_keyboard(bot, user), parse_mode="HTML"
    )


@router.pre_checkout_query()
async def process_pre_checkout(query: PreCheckoutQuery) -> None:
    is_valid = (
        query.invoice_payload == PRO_INVOICE_PAYLOAD
        and query.currency == STARS_CURRENCY
        and query.total_amount == settings.pro_price_stars
    )
    if is_valid:
        await query.answer(ok=True)
    else:
        logger.warning("Rejected pre-checkout from telegram_id=%s", query.from_user.id)
        await query.answer(
            ok=False, error_message="Счёт устарел. Откройте /pro и оформите подписку заново."
        )


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    payment = message.successful_payment
    if payment.invoice_payload != PRO_INVOICE_PAYLOAD or payment.currency != STARS_CURRENCY:
        logger.error("Unexpected payment %s", payment.telegram_payment_charge_id)
        return

    if payment.subscription_expiration_date is not None:
        expires_at = datetime.fromtimestamp(payment.subscription_expiration_date, UTC)
    else:
        expires_at = datetime.now(UTC) + timedelta(seconds=PRO_SUBSCRIPTION_SECONDS)

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id)
        is_new = await record_payment(
            session,
            user,
            charge_id=payment.telegram_payment_charge_id,
            amount_stars=payment.total_amount,
            expires_at=expires_at,
            is_recurring=bool(payment.is_recurring),
        )
        until = active_pro_until(user)

    logger.info(
        "Payment from telegram_id=%s stars=%s new=%s",
        message.from_user.id,
        payment.total_amount,
        is_new,
    )
    if is_new and until is not None:
        await message.answer(f"⭐ Спасибо! Pro активен до {until:%d.%m.%Y}.")


@router.message(F.refunded_payment)
async def process_refunded_payment(message: Message) -> None:
    charge_id = message.refunded_payment.telegram_payment_charge_id
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id)
        found = await refund_payment(session, user, charge_id)
    if not found:
        logger.error("Refund for unknown payment %s", charge_id)
        return
    logger.info("Refund processed for telegram_id=%s", message.from_user.id)
    await message.answer("Оплата возвращена, звёзды зачислены обратно.")


@router.message(Command("paysupport", "support"))
async def cmd_support(message: Message) -> None:
    await message.answer(
        "Вопросы по работе бота, оплате и возвратам: "
        f"{settings.support_contact}\n\n"
        "Для возврата укажите ваш Telegram ID и дату оплаты. ID есть на экране /pro."
    )


@router.message(Command("terms"))
async def cmd_terms(message: Message) -> None:
    await message.answer(
        "<b>Условия подписки Pro</b>\n\n"
        f"• Pro стоит {settings.pro_price_stars} ⭐ за 30 дней и снимает лимит "
        f"в {settings.free_card_limit} карточек.\n"
        "• Подписка продлевается автоматически, пока вы её не отмените в настройках Telegram.\n"
        "• После окончания подписки карточки сохраняются и доступны для повторения, "
        "но новые сверх лимита добавить нельзя.\n"
        "• Если Pro не заработал после оплаты, звёзды вернём: напишите в /paysupport.",
        parse_mode="HTML",
    )
