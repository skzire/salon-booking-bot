"""Configuration module. Loads and validates environment variables."""

import os
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ── Required settings ────────────────────────────────────────────────

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN is required in .env")

OWNER_ID_STR: str = os.getenv("OWNER_ID", "")
if not OWNER_ID_STR:
    raise ValueError("OWNER_ID is required in .env")
try:
    OWNER_ID: int = int(OWNER_ID_STR)
except (ValueError, TypeError):
    raise ValueError("OWNER_ID must be a valid integer")

CHANNEL_ID: str = os.getenv("CHANNEL_ID", "")
if not CHANNEL_ID:
    raise ValueError("CHANNEL_ID is required in .env")

CHANNEL_LINK: str = os.getenv("CHANNEL_LINK", "")
if not CHANNEL_LINK:
    raise ValueError("CHANNEL_LINK is required in .env")

CHANNEL_POST_ID: str = os.getenv("CHANNEL_POST_ID", "")
if not CHANNEL_POST_ID:
    raise ValueError("CHANNEL_POST_ID is required in .env")

# ── Timezone ─────────────────────────────────────────────────────────

TIMEZONE_STR: str = os.getenv("TIMEZONE", "Europe/Moscow")
try:
    TIMEZONE: ZoneInfo = ZoneInfo(TIMEZONE_STR)
except ZoneInfoNotFoundError:
    raise ValueError(f"Unknown timezone: {TIMEZONE_STR}")

# ── Business data (centralised for easy editing) ─────────────────────

PRICES: list[tuple[str, str]] = [
    ("Френч", "1000 ₽"),
    ("Квадрат", "500 ₽"),
    ("Покрытие гель-лаком", "800 ₽"),
    ("Маникюр + покрытие", "1500 ₽"),
    ("Снятие чужого покрытия", "200 ₽"),
]

PORTFOLIO_URL: str = "https://ru.pinterest.com/crystalwithluv/_created/"

# ── Reminder settings ────────────────────────────────────────────────

REMINDER_HOURS_BEFORE: int = 24

# ── Database path ────────────────────────────────────────────────────

DB_PATH: str = os.getenv("DB_PATH", "manicure_bot.db")
