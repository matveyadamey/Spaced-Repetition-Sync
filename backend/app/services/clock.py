"""Current date in the application's timezone: review dates must not follow the server's."""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from app.config import settings


def _timezone() -> ZoneInfo | None:
    return ZoneInfo(settings.app_timezone) if settings.app_timezone else None


def current_date() -> date:
    return datetime.now(_timezone()).date()


def start_of_current_day() -> datetime:
    return datetime.combine(current_date(), time.min, tzinfo=_timezone() or UTC)
