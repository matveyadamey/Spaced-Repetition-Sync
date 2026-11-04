# обработка ошибок и сообщений, которые бот не понял

import logging

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import ErrorEvent, Message

from app.bot.handlers.utils import DeckManagementStates, SettingsStates
from app.bot.keyboards import main_menu_kb

logger = logging.getLogger(__name__)
router = Router()

ERROR_TEXT = "Что-то пошло не так. Попробуйте ещё раз или вернитесь в меню: /start"


async def on_error(event: ErrorEvent) -> bool:
    logger.error("Update handling failed", exc_info=event.exception)
    update = event.update
    try:
        if update.callback_query is not None:
            await update.callback_query.answer(ERROR_TEXT, show_alert=True)
        elif update.message is not None:
            await update.message.answer(ERROR_TEXT)
    except Exception:
        logger.warning("Could not report the error to the user", exc_info=True)
    return True


@router.message()
async def on_unknown_message(message: Message, state: FSMContext) -> None:
    current_state = await state.get_state()
    if current_state in (
        *DeckManagementStates.__state_names__,
        *SettingsStates.__state_names__,
    ):
        await message.answer("Нужен текст. Отправьте его одним сообщением или нажмите «Назад».")
        return
    await message.answer(
        "Этого я не понимаю. Выберите действие в меню:", reply_markup=main_menu_kb()
    )
