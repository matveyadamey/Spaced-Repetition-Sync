import secrets
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.card import Card
from app.models.deck import Deck
from app.models.progress import Progress
from app.models.review_session import ReviewSession
from app.models.user import User
from app.services.clock import current_date, start_of_current_day
from app.services.deck_service import NO_DECK_LABEL
from app.services.sm2 import apply_sm2

ALL_DECKS = -1


async def get_or_create_user(session: AsyncSession, telegram_id: int) -> User:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    if user is not None:
        return user
    user = User(telegram_id=telegram_id)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def deactivate_active_sessions(session: AsyncSession, user_id: int) -> None:
    await session.execute(
        update(ReviewSession)
        .where(ReviewSession.user_id == user_id, ReviewSession.is_active.is_(True))
        .values(is_active=False, finished_at=datetime.now(UTC))
    )


def _deck_filter(deck_id: int | None):
    if deck_id is None:
        return Card.deck_id.is_(None)
    if deck_id == ALL_DECKS:
        return true()
    return Card.deck_id == deck_id


async def list_reviewable_decks(session: AsyncSession, user: User) -> list[tuple[int | None, str]]:
    """Return decks for /review picker: колоды, где сегодня есть что повторять."""
    today = current_date(user.timezone)
    is_ready = or_(Progress.next_review <= today, Progress.last_reviewed_at.is_(None))

    named_ready = await session.execute(
        select(Card.deck_id, Deck.name)
        .join(Deck, Deck.id == Card.deck_id)
        .join(Progress, Progress.card_id == Card.id)
        .where(Card.user_id == user.id, Card.deck_id.is_not(None), is_ready)
        .distinct()
    )
    items: list[tuple[int | None, str]] = [
        (deck_id, deck_name) for deck_id, deck_name in named_ready.all()
    ]

    no_deck_ready = await session.scalar(
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(Card.user_id == user.id, Card.deck_id.is_(None), is_ready)
    )
    if no_deck_ready:
        items.append((None, NO_DECK_LABEL))

    items.sort(key=lambda x: (x[0] is not None, (x[1] or "").casefold()))
    return items


async def start_review_session(
    session: AsyncSession,
    user: User,
    *,
    deck_id: int | None = None,
    difficulty: int = 3,  # 1: с оценкой «Легко», 2: «Легко» и «Средне», 3: все
) -> ReviewSession | None:
    today = current_date(user.timezone)
    deck_clause = _deck_filter(deck_id)

    if difficulty == 1:
        due_q_filter = Progress.q == 5
        include_new_cards = False
    elif difficulty == 2:
        due_q_filter = Progress.q.in_([3, 5])
        include_new_cards = False
    else:  # 3 - "все"
        due_q_filter = Progress.q.in_([1, 2, 3, 5])
        include_new_cards = True

    due_result = await session.execute(
        select(Card.id)
        .join(Progress, Progress.card_id == Card.id)
        .where(
            Card.user_id == user.id,
            Progress.next_review <= today,
            Progress.last_reviewed_at.is_not(None),
            deck_clause,
            due_q_filter,
        )
        .order_by(Progress.next_review.asc(), Card.id.asc())
    )
    card_ids = list(due_result.scalars().all())

    if include_new_cards:
        new_result = await session.execute(
            select(Card.id)
            .join(Progress, Progress.card_id == Card.id)
            .where(Card.user_id == user.id, Progress.last_reviewed_at.is_(None), deck_clause)
            .order_by(Card.id.asc())
            .limit(settings.max_new_cards_per_session)
        )
        card_ids += list(new_result.scalars().all())

    if not card_ids:
        return None

    await deactivate_active_sessions(session, user.id)

    review_session = ReviewSession(
        user_id=user.id,
        session_id=secrets.token_urlsafe(16),
        card_ids=card_ids,
        current_index=0,
        reviewed_count=0,
        is_active=True,
    )
    session.add(review_session)
    await session.commit()
    await session.refresh(review_session)
    return review_session


async def get_active_session(
    session: AsyncSession, user_id: int, session_id: str
) -> ReviewSession | None:
    result = await session.execute(
        select(ReviewSession).where(
            ReviewSession.user_id == user_id,
            ReviewSession.session_id == session_id,
            ReviewSession.is_active.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def has_reviewed_cards(session: AsyncSession, user: User, deck_id: int | None) -> bool:
    """Есть ли в колоде карточки, которые уже повторяли хотя бы раз."""
    count = await session.scalar(
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(
            Card.user_id == user.id,
            Progress.last_reviewed_at.is_not(None),
            _deck_filter(deck_id),
        )
    )
    return bool(count)


async def get_current_card(session: AsyncSession, review_session: ReviewSession) -> Card | None:
    """Return the current card, skipping cards deleted by a sync during the session."""
    start_index = review_session.current_index
    card = None
    while review_session.current_index < len(review_session.card_ids):
        card_id = review_session.card_ids[review_session.current_index]
        result = await session.execute(
            select(Card).options(selectinload(Card.progress)).where(Card.id == card_id)
        )
        card = result.scalar_one_or_none()
        if card is not None:
            break
        review_session.current_index += 1

    if review_session.current_index != start_index:
        if card is None:
            review_session.is_active = False
            review_session.finished_at = datetime.now(UTC)
        await session.commit()
    return card


async def rate_current_card(
    session: AsyncSession,
    review_session: ReviewSession,
    card_id: int,
    q: int,
) -> tuple[bool, int]:
    """Rate current card. Returns (finished, reviewed_count)."""
    if review_session.current_index >= len(review_session.card_ids):
        return True, review_session.reviewed_count

    expected_card_id = review_session.card_ids[review_session.current_index]
    if expected_card_id != card_id:
        return False, review_session.reviewed_count

    result = await session.execute(select(Progress).where(Progress.card_id == card_id))
    progress = result.scalar_one_or_none()
    if progress is None:
        return False, review_session.reviewed_count

    user = await session.get(User, review_session.user_id)
    sm2 = apply_sm2(
        today=current_date(user.timezone if user else None),
        q=q,
        interval=progress.interval,
        ease_factor=progress.ease_factor,
        repetition=progress.repetition,
    )
    progress.q = q
    progress.interval = sm2.interval
    progress.ease_factor = sm2.ease_factor
    progress.repetition = sm2.repetition
    progress.next_review = sm2.next_review
    progress.last_reviewed_at = datetime.now(UTC)
    progress.updated_at = datetime.now(UTC)

    review_session.current_index += 1
    review_session.reviewed_count += 1

    finished = review_session.current_index >= len(review_session.card_ids)
    if finished:
        review_session.is_active = False
        review_session.finished_at = datetime.now(UTC)

    await session.commit()
    return finished, review_session.reviewed_count


async def get_today_counts(session: AsyncSession, user: User) -> tuple[int, int]:
    """Return (cards to review, of them new), as a review of all decks would show them."""
    base = (
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(Card.user_id == user.id)
    )
    due = await session.scalar(
        base.where(
            Progress.last_reviewed_at.is_not(None),
            Progress.next_review <= current_date(user.timezone),
        )
    )
    new = await session.scalar(base.where(Progress.last_reviewed_at.is_(None)))
    new = min(new or 0, settings.max_new_cards_per_session)
    return (due or 0) + new, new


async def get_stats(session: AsyncSession, user: User) -> dict[str, int | float]:
    today = current_date(user.timezone)
    start_of_day = start_of_current_day(user.timezone)

    total = await session.scalar(
        select(func.count()).select_from(Card).where(Card.user_id == user.id)
    )
    total = total or 0

    due = await session.scalar(
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(Card.user_id == user.id, Progress.next_review <= today)
    )
    due = due or 0

    reviewed_today = await session.scalar(
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(
            Card.user_id == user.id,
            Progress.last_reviewed_at >= start_of_day,
        )
    )
    reviewed_today = reviewed_today or 0

    learned = await session.scalar(
        select(func.count())
        .select_from(Card)
        .join(Progress, Progress.card_id == Card.id)
        .where(Card.user_id == user.id, Progress.repetition >= 2)
    )
    learned = learned or 0
    learned_pct = 0 if total == 0 else round(learned / total * 100)

    return {
        "total": total,
        "due": due,
        "reviewed_today": reviewed_today,
        "learned_pct": learned_pct,
    }


async def reset_progress(session: AsyncSession, user: User) -> int:
    today = current_date(user.timezone)
    now = datetime.now(UTC)
    result = await session.execute(
        select(Progress).join(Card, Card.id == Progress.card_id).where(Card.user_id == user.id)
    )
    rows = list(result.scalars().all())
    for progress in rows:
        progress.q = 1
        progress.last_reviewed_at = None
        progress.interval = 1
        progress.ease_factor = 2.5
        progress.repetition = 0
        progress.next_review = today
        progress.updated_at = now
    await deactivate_active_sessions(session, user.id)
    await session.commit()
    return len(rows)


async def find_card_by_question(session: AsyncSession, user: User, question: str) -> Card | None:
    cleaned = question.strip()
    result = await session.execute(
        select(Card).where(Card.user_id == user.id, Card.question == cleaned)
    )
    return result.scalar_one_or_none()


async def set_card_deck(
    session: AsyncSession, user: User, card_id: int, deck_id: int | None
) -> Card | None:
    result = await session.execute(select(Card).where(Card.user_id == user.id, Card.id == card_id))
    card = result.scalar_one_or_none()
    if card is None:
        return None
    if deck_id is not None:
        deck_result = await session.execute(
            select(Deck).where(Deck.user_id == user.id, Deck.id == deck_id)
        )
        if deck_result.scalar_one_or_none() is None:
            raise ValueError("Колода не найдена")
    card.deck_id = deck_id
    card.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(card)
    return card
