"""Admin management service.

Delegates to database layer but adds business-rule checks
(e.g. OWNER_ID always retains owner rights).
"""

import logging

import database as db
from config import OWNER_ID

logger = logging.getLogger(__name__)


async def is_admin(user_id: int) -> bool:
    """Check whether *user_id* has admin or owner rights.

    OWNER_ID always counts as an admin even if the DB row is missing
    (defensive fallback).
    """
    if user_id == OWNER_ID:
        return True
    return await db.is_admin(user_id)


async def is_owner(user_id: int) -> bool:
    """Check whether *user_id* is the owner."""
    if user_id == OWNER_ID:
        return True
    return await db.is_owner(user_id)


async def get_admins() -> list[dict]:
    """Return all administrators."""
    return await db.get_admins()


async def add_admin(user_id: int, added_by: int) -> tuple[bool, str]:
    """Add a regular admin.  Returns (success, message).

    Only the owner can add admins.  The new admin must not be the owner
    and must not already be an admin.
    """
    # Only owner can add
    if not await is_owner(added_by):
        return False, "Только владелец может добавлять администраторов."

    # Cannot add owner as admin
    if user_id == OWNER_ID:
        return False, "Владелец уже имеет права owner."

    # Check not already admin
    if await is_admin(user_id):
        return False, "Этот пользователь уже является администратором."

    success = await db.add_admin(user_id, added_by)
    if success:
        logger.info("Admin %d added by %d", user_id, added_by)
        return True, "Администратор успешно добавлен."
    return False, "Не удалось добавить администратора."


async def remove_admin(user_id: int, removed_by: int) -> tuple[bool, str]:
    """Remove a regular admin.  Returns (success, message).

    Only the owner can remove admins.  The owner cannot be removed.
    """
    if not await is_owner(removed_by):
        return False, "Только владелец может удалять администраторов."

    if user_id == OWNER_ID:
        return False, "Владелец не может быть удалён."

    success = await db.remove_admin(user_id)
    if success:
        logger.info("Admin %d removed by %d", user_id, removed_by)
        return True, "Администратор успешно удалён."
    return False, "Не удалось удалить администратора (не найден или является владельцем)."
