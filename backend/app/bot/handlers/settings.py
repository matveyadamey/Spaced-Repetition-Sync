import logging
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.handlers.utils import SettingsStates
from app.bot.keyboards import (
    back_to_main_kb,
    back_to_settings_kb,
    reset_confirm_keyboard,
    timezone_kb,
    token_confirm_kb,
    token_keyboard,
)
from app.config import settings as app_settings
from app.database import AsyncSessionLocal
from app.services.clock import is_valid_timezone, local_now, utc_offset_label
from app.services.notification_service import get_allow_notifications, set_notifications_permission
from app.services.review_service import get_or_create_user, get_stats, reset_progress
from app.services.token_service import generate_token, hash_token

logger = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data == "menu_token")
async def cmd_token(callback: CallbackQuery) -> None:
    """Новый токен: если токен уже есть, сначала спрашиваем подтверждение"""
    if callback.from_user is None:
        return
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user.id)
        has_token = user.token_hash is not None

    if has_token:
        await callback.message.edit_text(
            text=(
                "<b>🔑 Новый токен</b>\n\n"
                "Текущий токен сразу перестанет работать, и плагин Obsidian "
                "надо будет настроить заново. Выпустить новый?"
            ),
            reply_markup=token_confirm_kb(),
            parse_mode="HTML",
        )
        return
    await _issue_token(callback)


@router.callback_query(F.data == "token:confirm")
async def on_token_confirm(callback: CallbackQuery) -> None:
    await callback.answer()
    await _issue_token(callback)


async def _issue_token(callback: CallbackQuery) -> None:
    token = generate_token()
    token_hash = hash_token(token)
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user.id)
        user.token_hash = token_hash
        await session.commit()
    logger.info("Token generated for telegram_id=%s", callback.from_user.id)

    text = (
        f"<b>🔑 Новый токен</b>\n\n"
        f"<code>{token}</code>\n\n"
        "Нажмите «📋 Скопировать токен» и вставьте в настройки плагина Obsidian.\n\n"
        "⚠️ Старый токен автоматически перестаёт работать. Если не успели скопировать — "
        "просто сгенерируйте новый."
    )

    await callback.message.edit_text(
        text=text,
        reply_markup=token_keyboard(token),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "menu_stats")
async def cmd_stats(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.from_user is None:
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user.id)
        stats = await get_stats(session, user)
    logger.info("Stats viewed by telegram_id=%s", callback.from_user.id)
    await callback.message.edit_text(
        text=(
            f"<b>Статистика</b>\n\n"
            f"Всего карточек: {stats['total']}\n"
            f"К повторению сегодня: {stats['due']}\n"
            f"Повторено сегодня: {stats['reviewed_today']}\n"
            f"Изучено: {stats['learned_pct']}%"
        ),
        reply_markup=back_to_main_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "menu_reset")
async def cmd_reset(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    await callback.answer()
    logger.info("Reset requested by telegram_id=%s", callback.from_user.id)
    await callback.message.edit_text(
        text="<b>Сброс прогресса</b>\n\nСбросить весь прогресс обучения?\nКарточки останутся, но интервалы повторения будут обнулены.",
        reply_markup=reset_confirm_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("reset:"))
async def on_reset_callback(callback: CallbackQuery) -> None:
    if callback.from_user is None or callback.data is None or callback.message is None:
        return
    action = callback.data.split(":", 1)[1]
    if action == "cancel":
        await callback.message.edit_text("Сброс отменён.", reply_markup=back_to_main_kb())
        await callback.answer()
        return
    if action == "confirm":
        async with AsyncSessionLocal() as session:
            user = await get_or_create_user(session, callback.from_user.id)
            count = await reset_progress(session, user)
        await callback.message.edit_text(
            f"<b>Прогресс сброшен.</b>\nКарточек обновлено: {count}",
            reply_markup=back_to_main_kb(),
            parse_mode="HTML",
        )
        await callback.answer()
        return
    await callback.answer()


@router.callback_query(F.data == "disable_notifications")
async def cmd_disable_notifications(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    await callback.answer()

    await set_notifications_permission(callback.from_user.id, False)

    await callback.message.edit_text(
        text="Уведомления отключены",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")],
                [
                    InlineKeyboardButton(
                        text="Включить уведомления", callback_data="enable_notifications"
                    )
                ],
            ]
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "enable_notifications")
async def cmd_enable_notifications(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    await callback.answer()

    await set_notifications_permission(callback.from_user.id, True)

    await callback.message.edit_text(
        text="Уведомления включены",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="◀️ Назад в главное меню", callback_data="back_to_main")],
                [
                    InlineKeyboardButton(
                        text="Отключить уведомления", callback_data="disable_notifications"
                    )
                ],
            ]
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "settings")
async def settings_menu(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if callback.from_user is None:
        return
    await callback.answer()
    if state is not None:
        await state.clear()

    allow = await get_allow_notifications(callback.from_user.id)
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user.id)
        timezone = user.timezone

    builder = InlineKeyboardBuilder()

    builder.button(
        text="Отключить уведомления" if allow else "Включить уведомления",
        callback_data="disable_notifications" if allow else "enable_notifications",
    )
    builder.button(text="🌍 Часовой пояс", callback_data="menu_timezone")
    builder.button(text="📦 Установка плагина", callback_data="menu_install")
    builder.button(text="🔑 Получить новый токен", callback_data="menu_token")
    builder.button(text="Сброс прогресса", callback_data="menu_reset")
    builder.button(
        text="◀️ Назад в главное меню",
        callback_data="back_to_main",
    )

    builder.adjust(1)

    status = "Включены" if allow else "Отключены"

    await callback.message.edit_text(
        text=(
            f"⚙️ <b>Настройки</b>\n\nУведомления: <b>{status}</b>\n"
            f"Часовой пояс: <b>{_timezone_label(timezone)}</b>"
        ),
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )


def _timezone_label(timezone: str | None) -> str:
    name = timezone or app_settings.app_timezone or "время сервера"
    return f"{escape(name)} ({utc_offset_label(timezone)})"


async def _save_timezone(telegram_id: int, timezone: str) -> str:
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, telegram_id)
        user.timezone = timezone
        await session.commit()
    logger.info("Timezone set: telegram_id=%s timezone=%s", telegram_id, timezone)
    return (
        f"Часовой пояс: <b>{_timezone_label(timezone)}</b>\n"
        f"Сейчас там {local_now(timezone):%H:%M}. "
        "Новый день и напоминание теперь считаются по этому времени."
    )


@router.callback_query(F.data == "menu_timezone")
async def show_timezone_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        text=(
            "🌍 <b>Часовой пояс</b>\n\n"
            "От него зависит, когда начинается новый день и приходит напоминание."
        ),
        reply_markup=timezone_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("tz:"))
async def on_timezone_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    timezone = callback.data.split(":", 1)[1]
    if not is_valid_timezone(timezone):
        await callback.answer("Неизвестный часовой пояс.", show_alert=True)
        return
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        text=await _save_timezone(callback.from_user.id, timezone),
        reply_markup=back_to_settings_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "tz_other")
async def prompt_timezone_text(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(SettingsStates.waiting_for_timezone)
    await callback.message.edit_text(
        text=(
            "Отправьте название пояса в формате IANA, например "
            "<code>Asia/Tbilisi</code> или <code>America/New_York</code>."
        ),
        reply_markup=back_to_settings_kb(),
        parse_mode="HTML",
    )


@router.message(SettingsStates.waiting_for_timezone, F.text)
async def process_timezone_text(message: Message, state: FSMContext) -> None:
    timezone = message.text.strip()
    if not is_valid_timezone(timezone):
        await message.answer(
            f"Не знаю пояс <code>{escape(timezone)}</code>. "
            "Пример правильного названия: <code>Asia/Tbilisi</code>.",
            reply_markup=back_to_settings_kb(),
            parse_mode="HTML",
        )
        return
    await state.clear()
    await message.answer(
        await _save_timezone(message.from_user.id, timezone),
        reply_markup=back_to_settings_kb(),
        parse_mode="HTML",
    )
