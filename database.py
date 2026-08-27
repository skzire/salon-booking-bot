"""SQLite database layer using aiosqlite.

All table creation, CRUD operations, and the atomic booking function
live here.  The module exposes a single shared connection that is opened
in ``init_db`` and closed in ``close_db``.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

import aiosqlite

from config import DB_PATH, OWNER_ID

logger = logging.getLogger(__name__)

# ── Connection singleton ──────────────────────────────────────────────

_db: Optional[aiosqlite.Connection] = None


async def get_db() -> aiosqlite.Connection:
    """Return the shared database connection (opened lazily)."""
    global _db
    if _db is None:
        _db = await aiosqlite.connect(DB_PATH, isolation_level=None)
        _db.row_factory = aiosqlite.Row
        await _db.execute("PRAGMA foreign_keys = ON")
        await _db.execute("PRAGMA journal_mode = WAL")
    return _db


# ── Initialisation ────────────────────────────────────────────────────

async def init_db() -> None:
    """Create all tables if they do not exist."""
    db = await get_db()

    await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id  INTEGER PRIMARY KEY,
            username TEXT,
            name     TEXT,
            phone    TEXT,
            created_at TEXT NOT NULL
        )
    """)

    await db.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id  INTEGER PRIMARY KEY,
            role     TEXT NOT NULL,
            added_at TEXT NOT NULL,
            added_by INTEGER
        )
    """)

    await db.execute("""
        CREATE TABLE IF NOT EXISTS work_days (
            id     INTEGER PRIMARY KEY AUTOINCREMENT,
            date   TEXT UNIQUE NOT NULL,
            status TEXT NOT NULL
        )
    """)

    await db.execute("""
        CREATE TABLE IF NOT EXISTS slots (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            work_day_id INTEGER NOT NULL,
            date        TEXT NOT NULL,
            time        TEXT NOT NULL,
            status      TEXT NOT NULL DEFAULT 'free',
            FOREIGN KEY (work_day_id) REFERENCES work_days(id)
        )
    """)

    await db.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER NOT NULL,
            slot_id    INTEGER NOT NULL,
            name       TEXT NOT NULL,
            phone      TEXT NOT NULL,
            status     TEXT NOT NULL,
            job_id     TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id),
            FOREIGN KEY (slot_id) REFERENCES slots(id)
        )
    """)

    await db.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    # ── Indexes ───────────────────────────────────────────────────────
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_slots_date ON slots(date)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_slots_work_day_id ON slots(work_day_id)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_slots_status ON slots(status)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_appointments_user_id ON appointments(user_id)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_appointments_status ON appointments(status)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_appointments_slot_id ON appointments(slot_id)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_days_date ON work_days(date)"
    )
    await db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_days_status ON work_days(status)"
    )

    logger.info("Database initialised")


async def close_db() -> None:
    """Close the shared database connection."""
    global _db
    if _db is not None:
        await _db.close()
        _db = None
        logger.info("Database connection closed")


# ── Owner / Admin helpers ─────────────────────────────────────────────

async def ensure_owner() -> None:
    """Guarantee that OWNER_ID exists in the admins table with role 'owner'."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT role FROM admins WHERE user_id = ?", (OWNER_ID,)
    )
    row = await cursor.fetchone()
    if row is None:
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO admins (user_id, role, added_at, added_by) VALUES (?, 'owner', ?, ?)",
            (OWNER_ID, now, OWNER_ID),
        )
        logger.info("Owner %s created in admins table", OWNER_ID)
    elif row["role"] != "owner":
        await db.execute(
            "UPDATE admins SET role = 'owner' WHERE user_id = ?", (OWNER_ID,)
        )
        logger.info("Owner %s role corrected to 'owner'", OWNER_ID)


async def is_admin(user_id: int) -> bool:
    """Check whether *user_id* has admin or owner rights."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT 1 FROM admins WHERE user_id = ?", (user_id,)
    )
    return await cursor.fetchone() is not None


async def is_owner(user_id: int) -> bool:
    """Check whether *user_id* has the owner role."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT 1 FROM admins WHERE user_id = ? AND role = 'owner'", (user_id,)
    )
    return await cursor.fetchone() is not None


async def get_admins() -> list[dict]:
    """Return all administrators (owner + admins)."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT user_id, role, added_at, added_by FROM admins ORDER BY role, added_at"
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def add_admin(user_id: int, added_by: int) -> bool:
    """Add a regular admin. Returns True on success."""
    db = await get_db()
    # Prevent duplicates and prevent creating owner via this function
    cursor = await db.execute(
        "SELECT role FROM admins WHERE user_id = ?", (user_id,)
    )
    row = await cursor.fetchone()
    if row is not None:
        return False  # Already an admin/owner
    now = datetime.now(timezone.utc).isoformat()
    await db.execute(
        "INSERT INTO admins (user_id, role, added_at, added_by) VALUES (?, 'admin', ?, ?)",
        (user_id, now, added_by),
    )
    logger.info("Admin %d added by %d", user_id, added_by)
    return True


async def remove_admin(user_id: int) -> bool:
    """Remove a regular admin (owner cannot be removed). Returns True on success."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT role FROM admins WHERE user_id = ?", (user_id,)
    )
    row = await cursor.fetchone()
    if row is None or row["role"] == "owner":
        return False
    await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
    logger.info("Admin %d removed", user_id)
    return True


# ── Users ─────────────────────────────────────────────────────────────

async def get_or_create_user(user_id: int, username: Optional[str]) -> dict:
    """Return the user row, creating it if necessary."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT user_id, username, name, phone, created_at FROM users WHERE user_id = ?",
        (user_id,),
    )
    row = await cursor.fetchone()
    if row is not None:
        # Update username if changed
        if username and row["username"] != username:
            await db.execute(
                "UPDATE users SET username = ? WHERE user_id = ?", (username, user_id)
            )
        return dict(row)

    now = datetime.now(timezone.utc).isoformat()
    await db.execute(
        "INSERT INTO users (user_id, username, name, phone, created_at) VALUES (?, ?, NULL, NULL, ?)",
        (user_id, username, now),
    )
    return {"user_id": user_id, "username": username, "name": None, "phone": None, "created_at": now}


async def update_user_info(user_id: int, name: str, phone: str) -> None:
    """Update the user's name and phone."""
    db = await get_db()
    await db.execute(
        "UPDATE users SET name = ?, phone = ? WHERE user_id = ?", (name, phone, user_id)
    )


# ── Work days ─────────────────────────────────────────────────────────

async def add_work_day(date: str) -> bool:
    """Add a work day with status 'open'. Returns True if created, False if already exists."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, status FROM work_days WHERE date = ?", (date,)
    )
    row = await cursor.fetchone()
    if row is not None:
        # If closed, re-open it
        if row["status"] == "closed":
            await db.execute(
                "UPDATE work_days SET status = 'open' WHERE id = ?", (row["id"],)
            )
            logger.info("Work day %s re-opened", date)
            return True
        return False  # Already open
    await db.execute(
        "INSERT INTO work_days (date, status) VALUES (?, 'open')", (date,)
    )
    logger.info("Work day %s added", date)
    return True


async def close_work_day(date: str) -> bool:
    """Set a work day status to 'closed'. Returns True on success."""
    db = await get_db()
    cursor = await db.execute(
        "UPDATE work_days SET status = 'closed' WHERE date = ? AND status = 'open'", (date,)
    )
    if cursor.rowcount == 0:
        return False
    logger.info("Work day %s closed", date)
    return True


async def get_work_days(status: Optional[str] = None) -> list[dict]:
    """Return work days, optionally filtered by status."""
    db = await get_db()
    if status:
        cursor = await db.execute(
            "SELECT id, date, status FROM work_days WHERE status = ? ORDER BY date",
            (status,),
        )
    else:
        cursor = await db.execute(
            "SELECT id, date, status FROM work_days ORDER BY date"
        )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_work_day(date: str) -> Optional[dict]:
    """Return a single work day by date."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, date, status FROM work_days WHERE date = ?", (date,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def get_work_day_by_id(wd_id: int) -> Optional[dict]:
    """Return a single work day by id."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, date, status FROM work_days WHERE id = ?", (wd_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


# ── Slots ─────────────────────────────────────────────────────────────

async def add_slots(work_day_id: int, date: str, times: list[str]) -> list[int]:
    """Add free slots for a work day. Skips duplicates. Returns list of new slot IDs."""
    db = await get_db()
    created: list[int] = []
    for t in times:
        cursor = await db.execute(
            "SELECT id FROM slots WHERE date = ? AND time = ?", (date, t)
        )
        if await cursor.fetchone() is not None:
            continue  # Duplicate
        cursor = await db.execute(
            "INSERT INTO slots (work_day_id, date, time, status) VALUES (?, ?, ?, 'free')",
            (work_day_id, date, t),
        )
        created.append(cursor.lastrowid)
    if created:
        logger.info("Added %d slot(s) for %s", len(created), date)
    return created


async def get_slots(date: str, status: Optional[str] = None) -> list[dict]:
    """Return slots for a date, optionally filtered by status."""
    db = await get_db()
    if status:
        cursor = await db.execute(
            "SELECT id, work_day_id, date, time, status FROM slots WHERE date = ? AND status = ? ORDER BY time",
            (date, status),
        )
    else:
        cursor = await db.execute(
            "SELECT id, work_day_id, date, time, status FROM slots WHERE date = ? ORDER BY time",
            (date,),
        )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_slot(slot_id: int) -> Optional[dict]:
    """Return a single slot by id."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, work_day_id, date, time, status FROM slots WHERE id = ?", (slot_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def delete_free_slot(slot_id: int) -> bool:
    """Delete a free slot. Returns True on success, False if slot is booked or not found."""
    db = await get_db()
    cursor = await db.execute(
        "DELETE FROM slots WHERE id = ? AND status = 'free'", (slot_id,)
    )
    if cursor.rowcount == 0:
        return False
    logger.info("Free slot %d deleted", slot_id)
    return True


# ── Appointments ──────────────────────────────────────────────────────

async def get_user_active_appointment(user_id: int) -> Optional[dict]:
    """Return the user's active appointment, or None."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, user_id, slot_id, name, phone, status, job_id, created_at "
        "FROM appointments WHERE user_id = ? AND status = 'active'",
        (user_id,),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def get_appointment(appointment_id: int) -> Optional[dict]:
    """Return a single appointment by id."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT id, user_id, slot_id, name, phone, status, job_id, created_at "
        "FROM appointments WHERE id = ?",
        (appointment_id,),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def cancel_appointment(appointment_id: int) -> bool:
    """Cancel an active appointment and free its slot atomically. Returns True on success."""
    db = await get_db()
    try:
        await db.execute("BEGIN IMMEDIATE")

        # Get the appointment to find slot_id
        cursor = await db.execute(
            "SELECT slot_id, status FROM appointments WHERE id = ?", (appointment_id,)
        )
        row = await cursor.fetchone()
        if row is None or row["status"] != "active":
            await db.execute("ROLLBACK")
            return False

        slot_id = row["slot_id"]
        await db.execute(
            "UPDATE appointments SET status = 'cancelled' WHERE id = ? AND status = 'active'",
            (appointment_id,),
        )
        await db.execute(
            "UPDATE slots SET status = 'free' WHERE id = ?", (slot_id,)
        )
        await db.execute("COMMIT")
        logger.info("Appointment %d cancelled, slot %d freed", appointment_id, slot_id)
        return True
    except Exception:
        try:
            await db.execute("ROLLBACK")
        except Exception:
            pass
        raise


async def update_appointment_job_id(appointment_id: int, job_id: Optional[str]) -> None:
    """Update the scheduler job_id for an appointment."""
    db = await get_db()
    await db.execute(
        "UPDATE appointments SET job_id = ? WHERE id = ?", (job_id, appointment_id)
    )


async def get_appointments_by_date(date: str) -> list[dict]:
    """Return all active appointments for a date."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT a.id, a.user_id, a.slot_id, a.name, a.phone, a.status, a.job_id, a.created_at, "
        "s.time as slot_time "
        "FROM appointments a "
        "JOIN slots s ON a.slot_id = s.id "
        "WHERE s.date = ? AND a.status = 'active' "
        "ORDER BY s.time",
        (date,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_active_appointments_with_slot() -> list[dict]:
    """Return all active appointments joined with slot date/time (for scheduler restore)."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT a.id, a.user_id, a.slot_id, a.name, a.phone, a.status, a.job_id, a.created_at, "
        "s.date as slot_date, s.time as slot_time "
        "FROM appointments a "
        "JOIN slots s ON a.slot_id = s.id "
        "WHERE a.status = 'active'"
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_schedule_for_date(date: str) -> list[dict]:
    """Return all slots for a date with booking info (for admin schedule view)."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT s.id as slot_id, s.time, s.status as slot_status, "
        "a.id as appointment_id, a.name as client_name, a.phone as client_phone, "
        "a.user_id as client_user_id, "
        "u.username as client_username "
        "FROM slots s "
        "LEFT JOIN appointments a ON s.id = a.slot_id AND a.status = 'active' "
        "LEFT JOIN users u ON a.user_id = u.user_id "
        "WHERE s.date = ? "
        "ORDER BY s.time",
        (date,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


# ── Atomic booking ────────────────────────────────────────────────────

async def book_slot_atomic(
    slot_id: int,
    user_id: int,
    name: str,
    phone: str,
) -> Optional[int]:
    """Atomically book a slot and create an appointment.

    Uses ``BEGIN IMMEDIATE`` to acquire a write lock, then:
    1. UPDATE slot status from 'free' → 'booked' (atomic check).
    2. Verify the user has no other active appointment.
    3. INSERT the appointment.

    Returns the new appointment_id on success, or ``None`` on failure
    (slot already booked, user already has active appointment, etc.).
    """
    db = await get_db()
    now = datetime.now(timezone.utc).isoformat()

    try:
        await db.execute("BEGIN IMMEDIATE")

        # Step 1: Atomically claim the slot
        cursor = await db.execute(
            "UPDATE slots SET status = 'booked' WHERE id = ? AND status = 'free'",
            (slot_id,),
        )
        if cursor.rowcount == 0:
            await db.execute("ROLLBACK")
            return None

        # Step 2: Verify user has no active appointment
        cursor = await db.execute(
            "SELECT id FROM appointments WHERE user_id = ? AND status = 'active'",
            (user_id,),
        )
        if await cursor.fetchone() is not None:
            # ROLLBACK automatically reverts the slot status change
            await db.execute("ROLLBACK")
            return None

        # Step 3: Create appointment
        cursor = await db.execute(
            "INSERT INTO appointments (user_id, slot_id, name, phone, status, job_id, created_at) "
            "VALUES (?, ?, ?, ?, 'active', NULL, ?)",
            (user_id, slot_id, name, phone, now),
        )
        appointment_id = cursor.lastrowid
        await db.execute("COMMIT")
        logger.info(
            "Slot %d booked by user %d, appointment %d",
            slot_id,
            user_id,
            appointment_id,
        )
        return appointment_id

    except Exception:
        try:
            await db.execute("ROLLBACK")
        except Exception:
            pass
        raise


# ── Close work day with cancellations ─────────────────────────────────

async def close_work_day_with_cancellations(date: str) -> list[dict]:
    """Close a work day and cancel all active appointments.

    Returns a list of dicts with cancelled appointment info
    (user_id, name, phone, slot_time, job_id) so the caller can
    send notifications and clean up scheduler jobs.
    """
    db = await get_db()
    now = datetime.now(timezone.utc).isoformat()

    try:
        await db.execute("BEGIN IMMEDIATE")

        # Get active appointments for this date
        cursor = await db.execute(
            "SELECT a.id, a.user_id, a.name, a.phone, a.job_id, s.time as slot_time "
            "FROM appointments a "
            "JOIN slots s ON a.slot_id = s.id "
            "WHERE s.date = ? AND a.status = 'active'",
            (date,),
        )
        rows = await cursor.fetchall()
        cancelled = [dict(r) for r in rows]

        # Cancel appointments
        for apt in cancelled:
            await db.execute(
                "UPDATE appointments SET status = 'cancelled' WHERE id = ?", (apt["id"],)
            )

        # Free all slots for this date
        await db.execute(
            "UPDATE slots SET status = 'free' WHERE date = ? AND status = 'booked'", (date,)
        )

        # Close the work day
        await db.execute(
            "UPDATE work_days SET status = 'closed' WHERE date = ? AND status = 'open'", (date,)
        )

        await db.execute("COMMIT")
        logger.info(
            "Work day %s closed, %d appointment(s) cancelled", date, len(cancelled)
        )
        return cancelled

    except Exception:
        try:
            await db.execute("ROLLBACK")
        except Exception:
            pass
        raise


# ── Settings (key-value store) ────────────────────────────────────────

async def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Return a setting value by key, or *default* if not found."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT value FROM settings WHERE key = ?", (key,)
    )
    row = await cursor.fetchone()
    return row["value"] if row else default


async def set_setting(key: str, value: str) -> None:
    """Insert or update a setting value."""
    db = await get_db()
    await db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


# ── Day summary (for calendar indicators) ─────────────────────────────

async def get_day_summaries(dates: list[str]) -> dict[str, dict]:
    """Return status info for multiple dates.

    For each date returns a dict with:
        is_work_day: bool
        work_day_status: 'open' | 'closed' | None
        has_free_slots: bool
        has_bookings: bool
        total_slots: int
        free_slots: int
        booked_slots: int
    """
    db = await get_db()
    result: dict[str, dict] = {}

    if not dates:
        return result

    placeholders = ",".join("?" * len(dates))
    cursor = await db.execute(
        f"SELECT date, status FROM work_days WHERE date IN ({placeholders})",
        dates,
    )
    wd_rows = await cursor.fetchall()
    wd_map: dict[str, str] = {r["date"]: r["status"] for r in wd_rows}

    cursor = await db.execute(
        f"SELECT date, status, COUNT(*) as cnt "
        f"FROM slots WHERE date IN ({placeholders}) "
        f"GROUP BY date, status",
        dates,
    )
    slot_rows = await cursor.fetchall()

    slot_map: dict[str, dict] = {}
    for r in slot_rows:
        d = r["date"]
        if d not in slot_map:
            slot_map[d] = {"free": 0, "booked": 0}
        slot_map[d][r["status"]] = r["cnt"]

    for d in dates:
        wd_status = wd_map.get(d)
        s = slot_map.get(d, {"free": 0, "booked": 0})
        result[d] = {
            "is_work_day": wd_status is not None,
            "work_day_status": wd_status,
            "has_free_slots": s.get("free", 0) > 0,
            "has_bookings": s.get("booked", 0) > 0,
            "total_slots": s.get("free", 0) + s.get("booked", 0),
            "free_slots": s.get("free", 0),
            "booked_slots": s.get("booked", 0),
        }

    return result
