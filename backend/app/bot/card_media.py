"""Send review card text, rendering LaTeX formulas as Telegram photos when needed."""

from __future__ import annotations

import logging

from aiogram.types import BufferedInputFile

from app.services.latex_service import render_text_formulas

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

    After LaTeX cards the previous message may be a photo, so edit_text can fail:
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


async def send_card_content(
    target,
    text: str,
    *,
    reply_markup=None,
) -> None:
    """
    Send card question/answer.

    Plain text → edit_text / answer (keeps review UX).
    With LaTeX → one photo of the full card (text + inline formulas);
    for callbacks the old message is deleted first because text cannot
    become a photo via edit.
    """
    caption, png = render_text_formulas(text)
    message = _as_message(target)
    is_callback = _is_callback_like(target)

    if png is None:
        if is_callback:
            await replace_message_text(target, text, reply_markup=reply_markup)
        else:
            await message.answer(text, reply_markup=reply_markup)
        return

    photo = BufferedInputFile(png, filename="card.png")
    logger.info("Sending full-card LaTeX image (%s bytes)", len(png))

    # Text is already inside the image; skip caption to avoid duplication.
    kwargs = {"reply_markup": reply_markup}
    if caption:
        kwargs["caption"] = caption

    if is_callback:
        await _safe_delete(message)
        await message.answer_photo(photo, **kwargs)
        return

    await message.answer_photo(photo, **kwargs)
