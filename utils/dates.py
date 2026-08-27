"""Date and time utility functions."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from config import TIMEZONE


def now_tz() -> datetime:
    """Return current datetime in the configured timezone."""
    return datetime.now(TIMEZONE)


def today_str() -> str:
    """Return today's date as YYYY-MM-DD."""
    return now_tz().strftime("%Y-%m-%d")


def format_date_display(date_str: str) -> str:
    """Format 'YYYY-MM-DD' → 'DD.MM.YYYY'."""
    return datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m.%Y")


def format_date_short(date_str: str) -> str:
    """Format 'YYYY-MM-DD' → 'DD.MM'."""
    return datetime.strptime(date_str, "%Y-%m-%d").strftime("%d.%m")


def parse_date(date_str: str) -> datetime:
    """Parse 'YYYY-MM-DD' into a naive date object."""
    return datetime.strptime(date_str, "%Y-%m-%d")


def is_past_datetime(date_str: str, time_str: str) -> bool:
    """Check whether *date_str time_str* is in the past (tz-aware)."""
    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    dt = dt.replace(tzinfo=TIMEZONE)
    return dt <= now_tz()


def is_past_date(date_str: str) -> bool:
    """Check whether *date_str* (whole day) is in the past."""
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TIMEZONE)
    return dt.date() < now_tz().date()


def generate_date_range(days: int = 60) -> list[str]:
    """Return a list of future date strings (YYYY-MM-DD) starting from today."""
    today = now_tz().date()
    return [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]


def time_remaining_until(date_str: str, time_str: str) -> timedelta | None:
    """Return timedelta until the visit, or None if already past."""
    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    dt = dt.replace(tzinfo=TIMEZONE)
    remaining = dt - now_tz()
    return remaining if remaining.total_seconds() > 0 else None


def visit_datetime(date_str: str, time_str: str) -> datetime:
    """Return a tz-aware datetime for the given date and time."""
    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=TIMEZONE)


def escape_html(text: str) -> str:
    """Escape HTML special characters to prevent injection."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
