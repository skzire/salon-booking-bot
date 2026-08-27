"""APScheduler setup and reminder management.

Uses ``AsyncIOScheduler`` from APScheduler 3.10.x with an in-memory
job store.  On startup, ``restore_reminders`` re-creates jobs for
active appointments whose visits are still in the future.
"""

import logging
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.memory import MemoryJobStore

import database as db
from config import TIMEZONE, REMINDER_HOURS_BEFORE
from utils.dates import now_tz, visit_datetime, time_remaining_until

logger = logging.getLogger(__name__)

# ── Scheduler singleton ───────────────────────────────────────────────

_scheduler: Optional[AsyncIOScheduler] = None


def get_scheduler() -> AsyncIOScheduler:
    """Return (and lazily create) the scheduler."""
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler(
            jobstores={"default": MemoryJobStore()},
            timezone=str(TIMEZONE),
        )
    return _scheduler


# ── Reminder callback ─────────────────────────────────────────────────

async def _send_reminder(bot_user_id_time: tuple) -> None:
    """Send a reminder message.  Called by APScheduler as a job.

    ``bot_user_id_time`` is a tuple of (bot, user_id, time_str) that
    APScheduler serialises via the job store.
    """
    bot, user_id, time_str = bot_user_id_time
    try:
        await bot.send_message(
            chat_id=user_id,
            text=f"🔔 Напоминаем, что вы записаны на маникюр завтра в {time_str}. Ждём вас 💅",
        )
    except Exception as e:
        logger.warning("Failed to send reminder to user %d: %s", user_id, e)


# ── Public API ────────────────────────────────────────────────────────

async def add_reminder(
    bot,
    appointment_id: int,
    user_id: int,
    date_str: str,
    time_str: str,
) -> Optional[str]:
    """Schedule a reminder job for an appointment.

    Returns the job_id string on success, or None if the reminder
    is not needed (visit is less than REMINDER_HOURS_BEFORE away
    or already past).
    """
    remaining = time_remaining_until(date_str, time_str)
    if remaining is None:
        return None  # Visit is past

    if remaining <= timedelta(hours=REMINDER_HOURS_BEFORE):
        return None  # Too close, no reminder

    scheduler = get_scheduler()
    job_id = f"reminder_{appointment_id}"

    reminder_dt = visit_datetime(date_str, time_str) - timedelta(hours=REMINDER_HOURS_BEFORE)

    try:
        scheduler.add_job(
            _send_reminder,
            trigger="date",
            run_date=reminder_dt,
            args=[(bot, user_id, time_str)],
            id=job_id,
            replace_existing=True,
        )
        logger.info(
            "Reminder scheduled: appointment %d, run at %s",
            appointment_id,
            reminder_dt.isoformat(),
        )
        return job_id
    except Exception as e:
        logger.error("Failed to schedule reminder for appointment %d: %s", appointment_id, e)
        return None


async def remove_reminder(job_id: str) -> None:
    """Remove a reminder job by its ID.  Silently ignores if the job does not exist."""
    if not job_id:
        return
    scheduler = get_scheduler()
    try:
        scheduler.remove_job(job_id)
        logger.info("Reminder job %s removed", job_id)
    except Exception:
        pass  # Job may already have been executed or removed


async def restore_reminders(bot) -> None:
    """Restore reminder jobs for active appointments after a bot restart.

    Called once during startup.  For each active appointment:
    - If the visit is in the past, skip.
    - If the visit is within REMINDER_HOURS_BEFORE, skip (too late for reminder).
    - Otherwise, schedule a reminder job if one does not already exist.
    """
    scheduler = get_scheduler()
    appointments = await db.get_active_appointments_with_slot()
    now = now_tz()
    restored = 0

    for apt in appointments:
        date_str = apt["slot_date"]
        time_str = apt["slot_time"]
        apt_id = apt["id"]
        user_id = apt["user_id"]
        existing_job_id = apt.get("job_id")

        remaining = time_remaining_until(date_str, time_str)
        if remaining is None:
            continue  # Past visit
        if remaining <= timedelta(hours=REMINDER_HOURS_BEFORE):
            continue  # Too close for reminder

        job_id = f"reminder_{apt_id}"

        # Skip if job already exists in scheduler
        try:
            if scheduler.get_job(job_id) is not None:
                continue
        except Exception:
            pass

        reminder_dt = visit_datetime(date_str, time_str) - timedelta(hours=REMINDER_HOURS_BEFORE)

        try:
            scheduler.add_job(
                _send_reminder,
                trigger="date",
                run_date=reminder_dt,
                args=[(bot, user_id, time_str)],
                id=job_id,
                replace_existing=True,
            )
            # Update job_id in DB if it was missing or different
            if existing_job_id != job_id:
                await db.update_appointment_job_id(apt_id, job_id)
            restored += 1
        except Exception as e:
            logger.error(
                "Failed to restore reminder for appointment %d: %s", apt_id, e
            )

    logger.info("Restored %d reminder job(s) on startup", restored)


def start_scheduler() -> None:
    """Start the APScheduler."""
    scheduler = get_scheduler()
    if not scheduler.running:
        scheduler.start()
        logger.info("Scheduler started")


def shutdown_scheduler() -> None:
    """Gracefully shut down the scheduler."""
    scheduler = get_scheduler()
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler shut down")
