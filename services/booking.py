"""Booking service – business logic for appointments."""

import logging
from typing import Optional

import database as db
from utils.dates import is_past_date, is_past_datetime

logger = logging.getLogger(__name__)


async def get_available_dates() -> list[str]:
    """Return dates of open work days that have at least one free slot
    and are not in the past.
    """
    work_days = await db.get_work_days(status="open")
    result: list[str] = []
    for wd in work_days:
        if is_past_date(wd["date"]):
            continue
        free_slots = await db.get_slots(wd["date"], status="free")
        if free_slots:
            result.append(wd["date"])
    return result


async def get_available_slots(date: str) -> list[dict]:
    """Return free slots for a date that are not in the past."""
    slots = await db.get_slots(date, status="free")
    result: list[dict] = []
    for s in slots:
        if not is_past_datetime(date, s["time"]):
            result.append(s)
    return result


async def book_appointment(
    slot_id: int,
    user_id: int,
    name: str,
    phone: str,
) -> tuple[Optional[int], str]:
    """Attempt to book a slot atomically.

    Returns (appointment_id, message).
    appointment_id is None on failure.
    """
    # Pre-flight checks (the atomic DB operation also checks, but
    # these give better error messages)
    slot = await db.get_slot(slot_id)
    if slot is None:
        return None, "Слот не найден."
    if slot["status"] != "free":
        return None, "Этот слот уже заняли. Выберите другое время."
    if is_past_datetime(slot["date"], slot["time"]):
        return None, "Нельзя записаться на прошедшее время."

    active = await db.get_user_active_appointment(user_id)
    if active is not None:
        return None, "У вас уже есть активная запись."

    appointment_id = await db.book_slot_atomic(slot_id, user_id, name, phone)
    if appointment_id is None:
        return None, "Не удалось забронировать слот. Возможно, его только что заняли."

    # Update user info
    await db.update_user_info(user_id, name, phone)

    return appointment_id, "Запись успешно создана!"


async def cancel_user_appointment(
    appointment_id: int, user_id: int
) -> tuple[bool, str, Optional[str]]:
    """Cancel a user's own appointment.

    Returns (success, message, job_id_to_remove).
    """
    apt = await db.get_appointment(appointment_id)
    if apt is None:
        return False, "Запись не найдена.", None
    if apt["user_id"] != user_id:
        return False, "Вы не можете отменить чужую запись.", None
    if apt["status"] != "active":
        return False, "Запись уже отменена.", None

    job_id = apt.get("job_id")
    success = await db.cancel_appointment(appointment_id)
    if success:
        logger.info("User %d cancelled appointment %d", user_id, appointment_id)
        return True, "Ваша запись отменена.", job_id
    return False, "Не удалось отменить запись.", None


async def cancel_appointment_by_admin(
    appointment_id: int, admin_id: int
) -> tuple[bool, str, Optional[str]]:
    """Cancel an appointment as an admin.

    Returns (success, message, job_id_to_remove).
    """
    apt = await db.get_appointment(appointment_id)
    if apt is None:
        return False, "Запись не найдена.", None
    if apt["status"] != "active":
        return False, "Запись уже отменена.", None

    job_id = apt.get("job_id")
    success = await db.cancel_appointment(appointment_id)
    if success:
        logger.info("Admin %d cancelled appointment %d", admin_id, appointment_id)
        return True, "Запись клиента отменена.", job_id
    return False, "Не удалось отменить запись.", None


async def get_user_booking_info(user_id: int) -> Optional[dict]:
    """Return the user's active appointment with slot info."""
    apt = await db.get_user_active_appointment(user_id)
    if apt is None:
        return None
    slot = await db.get_slot(apt["slot_id"])
    if slot is None:
        return None
    return {
        "appointment_id": apt["id"],
        "date": slot["date"],
        "time": slot["time"],
        "name": apt["name"],
        "phone": apt["phone"],
        "job_id": apt.get("job_id"),
    }


async def close_work_day_and_cancel(date: str) -> tuple[bool, list[dict]]:
    """Close a work day and cancel all active appointments.

    Returns (success, cancelled_appointments).
    Each cancelled appointment dict contains:
    user_id, name, phone, slot_time, job_id.
    """
    wd = await db.get_work_day(date)
    if wd is None or wd["status"] != "open":
        return False, []

    cancelled = await db.close_work_day_with_cancellations(date)
    return True, cancelled
