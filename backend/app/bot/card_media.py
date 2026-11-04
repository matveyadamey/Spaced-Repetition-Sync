"""Send review card text, using native Telegram rich messages for LaTeX formulas."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest

from app.services.latex_service import build_rich_message

logger = logging.getLogger(__name__)


def _is_callback_like(target) -> bool:
    return hasattr(target, "message") and getattr(target, "message", None) is not None


def _as_message(target):
    if _is_callback_like(target):
        return target.message
    return target


async def _safe_delete(message) -> None:
    delete = getattr(message, "delete", None)
    if delete is None:
        return
    try:
        await delete()
    except Exception:
        logger.debug("Could not delete previous review message", exc_info=True)


async def replace_message_text(target, text: str, *, reply_markup=None, parse_mode=None) -> None:
    """
    Replace current review message with text.

    The previous message may be a photo from an older bot version, so edit_text can fail:
    try edit_text → edit_caption → delete + answer.
    """
    message = _as_message(target)
    kwargs = {"reply_markup": reply_markup}
    if parse_mode is not None:
        kwargs["parse_mode"] = parse_mode

    edit_text = getattr(message, "edit_text", None)
    if edit_text is not None:
        try:
            await edit_text(text, **kwargs)
            return
        except Exception:
            logger.debug("edit_text failed; trying caption/answer", exc_info=True)

    edit_caption = getattr(message, "edit_caption", None)
    if edit_caption is not None:
        try:
            await edit_caption(caption=text, **kwargs)
            return
        except Exception:
            logger.debug("edit_caption failed; sending new message", exc_info=True)

    await _safe_delete(message)
    await message.answer(text, **kwargs)


async def _send_rich_message(target, rich_message, *, reply_markup=None) -> None:
    message = _as_message(target)
    if _is_callback_like(target):
        try:
            await message.edit_text(rich_message=rich_message, reply_markup=reply_markup)
            return
        except Exception:
            logger.debug("Rich edit_text failed; sending new message", exc_info=True)
        await _safe_delete(message)
    await message.answer_rich(rich_message, reply_markup=reply_markup)


async def send_card_content(
    target,
    text: str,
    *,
    reply_markup=None,
) -> None:
    """
    Send card question/answer.

    Plain text → edit_text / answer (keeps review UX).
    With LaTeX → rich message rendered natively by Telegram; if Telegram rejects
    it, the card is sent as plain text with the formula source visible.
    """
    rich_message = build_rich_message(text)
    if rich_message is not None:
        try:
            await _send_rich_message(target, rich_message, reply_markup=reply_markup)
            return
        except TelegramBadRequest:
            logger.warning("Telegram rejected rich message; sending plain text", exc_info=True)

    if _is_callback_like(target):
        await replace_message_text(target, text, reply_markup=reply_markup)
    else:
        await _as_message(target).answer(text, reply_markup=reply_markup)
