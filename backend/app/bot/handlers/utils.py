# состояния и общие функции

import logging

from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.bot.card_media import replace_message_text, send_card_content
from app.bot.keyboards import back_to_main_kb, main_menu_kb, show_answer_keyboard
from app.database import AsyncSessionLocal
from app.services.review_service import (
    ALL_DECKS,
    get_current_card,
    get_or_create_user,
    get_stats,
    get_today_counts,
    start_review_session,
)

logger = logging.getLogger(__name__)


# --- СОСТОЯНИЯ (STATES) ---
class DeckManagementStates(StatesGroup):
    waiting_for_add_name = State()
    waiting_for_delete_name = State()
    waiting_for_export_name = State()
    waiting_for_edit_question = State()


class SettingsStates(StatesGroup):
    waiting_for_timezone = State()


class OnboardingStates(StatesGroup):
    """Состояния онбординга"""

    welcome = State()
    token_step = State()
    install_step = State()
    card_step = State()
    finished = State()


# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
async def _send_error(target: Message | CallbackQuery, text: str) -> None:
    """Универсальная отправка ошибки"""
    if hasattr(target, "message") and hasattr(target.message, "edit_text"):
        await target.message.edit_text(text, reply_markup=back_to_main_kb())
    else:
        await target.answer(text, reply_markup=back_to_main_kb())


async def _send_question(target: Message | CallbackQuery, session_id: str, card) -> None:
    """Универсальная отправка вопроса (LaTeX → нативные формулы)."""
    await send_card_content(
        target,
        card.question,
        reply_markup=show_answer_keyboard(session_id, card.id),
    )


async def _start_deck_review(
    target: Message | CallbackQuery, user_telegram_id: int, deck_id: int | None, difficulty: int = 3
) -> None:
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, user_telegram_id)
        review_session = await start_review_session(
            session, user, deck_id=deck_id, difficulty=difficulty
        )
        if review_session is None:
            await _send_error(
                target,
                "На сегодня карточек для повторения нет."
                if deck_id == ALL_DECKS
                else "В этой колоде нет карточек для повторения.",
            )
            return
        card = await get_current_card(session, review_session)
        if card is None:
            await _send_error(target, "В этой колоде нет карточек для повторения.")
            return

        await _send_question(target, review_session.session_id, card)


def _cards_nominative(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "карточка"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "карточки"
    return "карточек"


def _main_menu_text(to_review: int, new: int, total: int) -> str:
    if to_review:
        new_line = f"\n\nНовых: {new}" if new else ""
        return f"<b>Сегодня {to_review} {_cards_nominative(to_review)}</b>{new_line}"
    if total:
        return "<b>На сегодня всё</b>\n\nСледующие карточки придут по расписанию."
    return (
        "<b>Карточек пока нет</b>\n\n"
        "Создайте их в Obsidian и отправьте командой «Отправить карточки на сервер»."
    )


async def show_main_menu(target: Message | CallbackQuery):
    """Универсальная функция показа главного меню"""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, target.from_user.id)
        to_review, new = await get_today_counts(session, user)
        stats = await get_stats(session, user)

    text = _main_menu_text(to_review, new, stats["total"])
    keyboard = main_menu_kb(can_review=to_review > 0)
    if hasattr(target, "message") and hasattr(target.message, "edit_text"):
        await replace_message_text(target, text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=keyboard, parse_mode="HTML")
