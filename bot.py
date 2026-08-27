"""Main entry point — bot initialisation, lifecycle, and polling."""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramAPIError

import database as db
from config import BOT_TOKEN
from scheduler import (
    start_scheduler,
    shutdown_scheduler,
    restore_reminders,
)

# ── Logging setup ─────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


# ── Global error handler ──────────────────────────────────────────────

async def on_error(event, update=None, exception=None):
    """Log unhandled exceptions without crashing the bot."""
    logger.exception("Unhandled exception in bot")
    return True


# ── Main ──────────────────────────────────────────────────────────────

async def main() -> None:
    """Bot lifecycle: init → start → poll → shutdown."""

    # 1. Initialise database
    await db.init_db()
    logger.info("Database initialised")

    # 2. Ensure owner exists in admins table
    await db.ensure_owner()
    logger.info("Owner ensured")

    # 3. Create bot and dispatcher
    bot = Bot(token=BOT_TOKEN)
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)

    # 4. Register global error handler
    dp.error.register(on_error)

    # 5. Register routers
    # IMPORTANT: admin & booking routers FIRST so FSM-specific handlers
    # (with StateFilter) catch messages like "🔙 Назад" before the universal
    # handler in user_router (which has no state filter).
    from handlers.admin import router as admin_router
    from handlers.booking import router as booking_router
    from handlers.subscription import router as subscription_router
    from handlers.user import router as user_router

    dp.include_router(admin_router)
    dp.include_router(booking_router)
    dp.include_router(subscription_router)
    dp.include_router(user_router)

    logger.info("Routers registered")

    # 6. Start scheduler
    start_scheduler()

    # 7. Restore reminder jobs from DB
    await restore_reminders(bot)
    logger.info("Reminders restored")

    # 8. Start polling
    logger.info("Bot starting polling…")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        # 9. Shutdown
        shutdown_scheduler()
        await bot.session.close()
        await db.close_db()
        logger.info("Bot shut down cleanly")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped by user")
