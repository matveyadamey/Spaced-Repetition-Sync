import logging

from aiogram import Bot
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.config import settings
from app.database import get_session
from app.models.card import Card
from app.models.user import User
from app.schemas.deck import DeckCreate, DeckListResponse, DeckOut
from app.schemas.sync import SyncRequest, SyncResponse
from app.services import deck_service
from app.services.notification_service import notify_card_limit
from app.services.pro_service import CardLimitExceeded
from app.services.sync_service import sync_cards

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["sync"])


def get_bot(request: Request) -> Bot | None:
    """Достаёт инстанс бота из app.state (создаётся один раз в lifespan)."""
    return getattr(request.app.state, "bot", None)


@router.get("/decks", response_model=DeckListResponse)
async def list_decks_endpoint(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> DeckListResponse:
    decks = await deck_service.list_decks(session, user)
    return DeckListResponse(decks=[DeckOut(id=d.id, name=d.name) for d in decks])


@router.post("/decks", response_model=DeckOut, status_code=status.HTTP_201_CREATED)
async def create_deck_endpoint(
    payload: DeckCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> DeckOut:
    try:
        deck = await deck_service.create_deck(session, user, payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DeckOut(id=deck.id, name=deck.name)


@router.post("/sync", response_model=SyncResponse)
async def sync_endpoint(
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SyncResponse | JSONResponse:
    body = await request.body()
    if len(body) > settings.max_request_body_bytes:
        logger.error("Sync rejected: payload too large for user_id=%s", user.id)
        return JSONResponse(
            status_code=413,
            content={"detail": "Request body exceeds 10 MB limit"},
        )

    try:
        payload = SyncRequest.model_validate_json(body)
    except Exception as exc:
        logger.error("Sync validation error for user_id=%s: %s", user.id, exc)
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    logger.info(
        "Sync started for user_id=%s source_file=%s deck=%s cards=%s",
        user.id,
        payload.source_file,
        payload.deck,
        len(payload.cards),
    )
    telegram_id = user.telegram_id

    if not payload.cards and not payload.allow_empty:
        existing = await session.scalar(
            select(func.count())
            .select_from(Card)
            .where(Card.user_id == user.id, Card.source_file == payload.source_file.strip())
        )
        if existing:
            logger.warning("Empty sync refused for user_id=%s", user.id)
            return JSONResponse(
                status_code=409,
                content={
                    "detail": (
                        f"В заметке не найдено карточек, а на сервере их {existing}. "
                        "Ничего не удалено. Проверьте разделитель и обновите плагин."
                    )
                },
            )

    try:
        result = await sync_cards(
            session,
            user,
            source_file=payload.source_file,
            deck=payload.deck,
            cards=payload.cards,
            bot=get_bot(request),
        )
    except CardLimitExceeded as exc:
        await session.rollback()
        logger.info("Sync rejected by card limit for telegram_id=%s", telegram_id)
        bot = get_bot(request)
        if bot is not None:
            await notify_card_limit(bot, telegram_id, exc.limit)
        return JSONResponse(
            status_code=402,
            content={
                "detail": (
                    f"Заметка не отправлена: достигнут лимит в {exc.limit} карточек. "
                    "Оформите Pro в Telegram-боте или удалите ненужные карточки."
                )
            },
        )
    except ValueError as exc:
        await session.rollback()
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    except Exception:
        await session.rollback()
        logger.exception("Sync failed for user_id=%s", user.id)
        raise

    logger.info(
        "Sync finished for user_id=%s added=%s updated=%s skipped=%s deleted=%s",
        user.id,
        result.added,
        result.updated,
        result.skipped,
        result.deleted,
    )
    return result
