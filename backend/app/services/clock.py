"""Current date in a user's timezone: review dates must not follow the server's."""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from app.config import settings


def _zone(timezone: str | None) -> ZoneInfo | None:
    key = timezone or settings.app_timezone
    return ZoneInfo(key) if key else None


def is_valid_timezone(timezone: str) -> bool:
    try:
        ZoneInfo(timezone)
    except Exception:
        return False
    return True


def local_now(timezone: str | None = None) -> datetime:
    return datetime.now(_zone(timezone))


def current_date(timezone: str | None = None) -> date:
    return local_now(timezone).date()


def start_of_current_day(timezone: str | None = None) -> datetime:
    return datetime.combine(current_date(timezone), time.min, tzinfo=_zone(timezone) or UTC)


def utc_offset_label(timezone: str | None = None) -> str:
    """Offset for display, for example UTC+3 or UTC+5:30."""
    offset = local_now(timezone).astimezone().utcoffset() if not _zone(timezone) else None
    offset = offset if offset is not None else local_now(timezone).utcoffset()
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours}:{rest:02d}" if rest else f"UTC{sign}{hours}"
