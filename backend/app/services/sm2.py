from dataclasses import dataclass
from datetime import date, timedelta

from app.services.clock import current_date

HARD_QUALITY = 2
MEDIUM_QUALITY = 3
HARD_EASE_PENALTY = 0.2

# Интервалы новой карточки: у классического SM-2 первый интервал всегда 1 день,
# и все кнопки показывали бы одно и то же.
NEW_CARD_INTERVALS = {HARD_QUALITY: 1, MEDIUM_QUALITY: 2}
NEW_CARD_EASY_INTERVAL = 4

# Доли полного интервала SM-2 для оценок ниже «Легко».
MEDIUM_SHARE = 0.5
HARD_SHARE = 0.15
MIN_HARD_INTERVAL = 2


@dataclass(frozen=True)
class SM2Result:
    interval: int
    ease_factor: float
    repetition: int
    next_review: date


def _next_interval(q: int, interval: int, ease_factor: float, repetition: int) -> int:
    """«Легко» берёт полный интервал SM-2, «Средне» и «Сложно» получают его долю."""
    if repetition == 0:
        return NEW_CARD_INTERVALS.get(q, NEW_CARD_EASY_INTERVAL)

    is_second_review = repetition == 1
    full_interval = 6 if is_second_review else max(1, round(interval * ease_factor))
    medium_interval = int(full_interval * MEDIUM_SHARE)
    if not is_second_review:
        medium_interval = max(medium_interval, interval + 1)

    if q == HARD_QUALITY:
        return max(MIN_HARD_INTERVAL, int(full_interval * HARD_SHARE))
    if q == MEDIUM_QUALITY:
        return medium_interval
    return max(full_interval, medium_interval + 1)


def apply_sm2(
    *,
    q: int,
    interval: int,
    ease_factor: float,
    repetition: int,
    today: date | None = None,
) -> SM2Result:
    """Apply SM-2 spaced repetition algorithm.

    Ease factor changes as in SM-2. Intervals are shorter than classic SM-2 for
    every rating except "easy", so each button leads to a different date.
    """
    if q not in (1, HARD_QUALITY, MEDIUM_QUALITY, 5):
        raise ValueError(f"Unsupported quality value: {q}")

    if today is None:
        today = current_date()

    if q == 1:
        new_interval = 1
        new_repetition = 0
    else:
        new_interval = _next_interval(q, interval, ease_factor, repetition)
        new_repetition = repetition + 1

    if q == HARD_QUALITY:
        new_ease_factor = max(1.3, ease_factor - HARD_EASE_PENALTY)
    else:
        new_ease_factor = max(1.3, ease_factor + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)))

    return SM2Result(
        interval=new_interval,
        ease_factor=new_ease_factor,
        repetition=new_repetition,
        next_review=today + timedelta(days=new_interval),
    )
