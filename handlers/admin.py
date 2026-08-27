"""Admin handler — settings panel, unified calendar with day detail view, settings editing."""

import logging
import re

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramAPIError

import database as db
from states.booking import AdminState, BookingState, SettingsState, BulkScheduleState
from config import OWNER_ID
from keyboards.user import main_reply_keyboard, back_reply_keyboard
from keyboards.admin import (
    admin_panel,
    admin_manage,
    admin_list,
    confirm_remove_admin,
    free_slots_keyboard,
    confirm_action,
    booked_slots_keyboard,
    day_detail_keyboard,
    bulk_schedule_start_keyboard,
    weekdays_keyboard,
    WEEKDAY_NAMES,
)
from keyboards.calendar import build_calendar_grid
from services.admins import is_admin, is_owner, get_admins, add_admin, remove_admin
from services.booking import close_work_day_and_cancel, cancel_appointment_by_admin
from services.notifications import (
    notify_user_cancellation,
    notify_user_work_day_closed,
    notify_admins_cancellation,
)
from utils.dates import (
    now_tz,
    format_date_display,
    generate_date_range,
    escape_html,
)

logger = logging.getLogger(__name__)

router = Router()


# ── /admin command ─────────────────────────────────────────────────────

@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    """Open the settings panel."""
    if not await is_admin(message.from_user.id):
        await message.answer("У вас нет прав администратора.")
        return
    owner = await is_owner(message.from_user.id)
    await message.answer("⚙️ <b>Настройки</b>", reply_markup=admin_panel(owner), parse_mode="HTML")


# ── Admin panel callback ──────────────────────────────────────────────

@router.callback_query(F.data == "admin:panel")
async def admin_panel_callback(callback: CallbackQuery) -> None:
    """Show settings panel."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    owner = await is_owner(callback.from_user.id)
    try:
        await callback.message.edit_text(
            "⚙️ <b>Настройки</b>",
            reply_markup=admin_panel(owner),
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()


# ══════════════════════════════════════════════════════════════════════
#  ADMIN CALENDAR — main entry + navigation
# ══════════════════════════════════════════════════════════════════════

async def _show_admin_calendar(
    target: CallbackQuery | Message,
    year: int | None = None,
    month: int | None = None,
) -> None:
    """Show the admin calendar with day-status indicators."""
    now = now_tz()
    y = year or now.year
    m = month or now.month

    # Generate all dates in the month
    import calendar as cal_module
    from datetime import date
    first_wd, num_days = cal_module.monthrange(y, m)
    month_dates = [f"{y:04d}-{m:02d}-{d:02d}" for d in range(1, num_days + 1)]

    # Get day summaries for indicators
    summaries = await db.get_day_summaries(month_dates)

    # All future dates are clickable for admin
    all_future = generate_date_range(90)
    available_set = set(all_future)

    kb = build_calendar_grid(
        year=y,
        month=m,
        available_dates=available_set,
        date_callback_prefix="adm:day",
        nav_mode="adm",
        back_callback="admin:panel",
        day_info=summaries,
        all_clickable=True,
    )

    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text("📅 <b>Календарь</b> — нажмите на день:", reply_markup=kb, parse_mode="HTML")
            await target.answer()
        except TelegramAPIError:
            await target.answer()
    else:
        await target.answer("📅 <b>Календарь</b> — нажмите на день:", reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "admin:calendar")
async def admin_calendar(callback: CallbackQuery) -> None:
    """Open admin calendar."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    await _show_admin_calendar(callback)


@router.callback_query(F.data.startswith("cal:prev:"))
async def calendar_prev(callback: CallbackQuery, state: FSMContext) -> None:
    """Navigate to previous month."""
    parts = callback.data.split(":")
    try:
        year_month = parts[2]
        mode = parts[3]
        year = int(year_month.split("-")[0])
        month = int(year_month.split("-")[1])
    except (IndexError, ValueError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    try:
        if mode == "book":
            from handlers.booking import _show_booking_calendar
            await _show_booking_calendar(callback, state, year, month)
        elif mode == "adm":
            await _show_admin_calendar(callback, year, month)
        else:
            await callback.answer()
    except Exception as e:
        logger.warning("Calendar prev navigation error: %s", e)
        try:
            await callback.answer("Ошибка навигации", show_alert=True)
        except Exception:
            pass


@router.callback_query(F.data.startswith("cal:next:"))
async def calendar_next(callback: CallbackQuery, state: FSMContext) -> None:
    """Navigate to next month."""
    parts = callback.data.split(":")
    try:
        year_month = parts[2]
        mode = parts[3]
        year = int(year_month.split("-")[0])
        month = int(year_month.split("-")[1])
    except (IndexError, ValueError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    try:
        if mode == "book":
            from handlers.booking import _show_booking_calendar
            await _show_booking_calendar(callback, state, year, month)
        elif mode == "adm":
            await _show_admin_calendar(callback, year, month)
        else:
            await callback.answer()
    except Exception as e:
        logger.warning("Calendar next navigation error: %s", e)
        try:
            await callback.answer("Ошибка навигации", show_alert=True)
        except Exception:
            pass


@router.callback_query(F.data == "cal:noop")
async def cal_noop(callback: CallbackQuery) -> None:
    """Do nothing (header / empty cell)."""
    await callback.answer()


@router.callback_query(F.data == "cal:na")
async def cal_not_available(callback: CallbackQuery) -> None:
    """Date not available."""
    await callback.answer("Этот день недоступен", show_alert=True)


@router.callback_query(F.data == "cal:past")
async def cal_past(callback: CallbackQuery) -> None:
    """Past date."""
    await callback.answer("Нельзя выбрать прошедшую дату", show_alert=True)


# ══════════════════════════════════════════════════════════════════════
#  UNIFIED DAY DETAIL VIEW
# ══════════════════════════════════════════════════════════════════════

async def _build_day_detail(date_str: str, user_id: int) -> tuple[str, InlineKeyboardMarkup] | None:
    """Build the day detail text and keyboard.

    Returns (text, keyboard) or None if user is not admin.
    """
    if not await is_admin(user_id):
        return None

    wd = await db.get_work_day(date_str)
    schedule = await db.get_schedule_for_date(date_str)
    owner = await is_owner(user_id)

    is_wd = wd is not None
    wd_status = wd["status"] if wd else None
    has_free = any(s["slot_status"] == "free" for s in schedule)
    has_bookings = any(s["slot_status"] == "booked" for s in schedule)

    # Build info text
    lines = [f"📅 <b>{escape_html(format_date_display(date_str))}</b>\n"]

    if not is_wd:
        lines.append("\n⬜ Не рабочий день")
    elif wd_status == "closed":
        lines.append("\n⬛ Рабочий день <b>закрыт</b>")
    else:
        lines.append("\n🟢 Рабочий день <b>открыт</b>")

    if schedule:
        lines.append("")
        for s in schedule:
            if s["slot_status"] == "free":
                lines.append(f"  {s['time']} — 🟢 свободно")
            else:
                uname = s.get("client_username")
                uid = s.get("client_user_id")
                name = escape_html(s.get("client_name") or "?")
                phone = escape_html(s.get("client_phone") or "?")
                if uname:
                    user_ref = f" @{uname}"
                elif uid:
                    user_ref = f' <a href="tg://user?id={uid}">профиль</a>'
                else:
                    user_ref = ""
                lines.append(f"  {s['time']} — 🔴 {name}, {phone}{user_ref}")
    elif is_wd and wd_status == "open":
        lines.append("\n  <i>Слоты ещё не добавлены</i>")

    text = "\n".join(lines)

    kb = day_detail_keyboard(
        date_str=date_str,
        is_work_day=is_wd,
        work_day_status=wd_status,
        has_free_slots=has_free,
        has_bookings=has_bookings,
        is_owner=owner,
    )

    return text, kb


async def _show_day_detail(callback: CallbackQuery, date_str: str) -> None:
    """Show the day detail view with slots, bookings, and action buttons."""
    result = await _build_day_detail(date_str, callback.from_user.id)
    if result is None:
        await callback.answer("Нет прав.", show_alert=True)
        return

    text, kb = result
    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("adm:day:") & ~F.data.contains(":open:") & ~F.data.contains(":close:") & ~F.data.contains(":add_slots:") & ~F.data.contains(":del_slots:") & ~F.data.contains(":cancel_apt:") & ~F.data.contains(":reopen:"))
async def admin_day_view(callback: CallbackQuery) -> None:
    """Admin clicked a date in the calendar — show day detail."""
    parts = callback.data.split(":")
    if len(parts) < 3:
        await callback.answer("Ошибка.", show_alert=True)
        return
    date_str = parts[2]
    await _show_day_detail(callback, date_str)


# ── Open work day ─────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm:day:open:"))
async def day_open(callback: CallbackQuery) -> None:
    """Open a work day from the day detail view."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]
    success = await db.add_work_day(date_str)
    if success:
        await callback.answer(f"✅ {format_date_display(date_str)} открыт как рабочий день")
    else:
        await callback.answer("Этот день уже открыт.")
    await _show_day_detail(callback, date_str)


# ── Close work day ────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm:day:close:"))
async def day_close(callback: CallbackQuery, bot: Bot) -> None:
    """Close a work day from the day detail view."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]

    apts = await db.get_appointments_by_date(date_str)
    if apts:
        try:
            await callback.message.edit_text(
                f"⚠️ Закрыть {format_date_display(date_str)}?\n"
                f"Будет отменено записей: {len(apts)}.\n\nПодтвердите:",
                reply_markup=confirm_action(
                    callback_data_yes=f"admin:do_close_day:{date_str}",
                    back_callback=f"adm:day:{date_str}",
                ),
            )
        except TelegramAPIError:
            await callback.answer()
        return

    success = await db.close_work_day(date_str)
    if success:
        await callback.answer(f"✅ {format_date_display(date_str)} закрыт")
    else:
        await callback.answer("Не удалось закрыть.")
    await _show_day_detail(callback, date_str)


@router.callback_query(F.data.startswith("admin:do_close_day:"))
async def do_close_day(callback: CallbackQuery, bot: Bot) -> None:
    """Actually close the work day and cancel appointments."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]

    success, cancelled = await close_work_day_and_cancel(date_str)
    if not success:
        await callback.answer("Не удалось закрыть рабочий день.", show_alert=True)
        return

    for apt in cancelled:
        job_id = apt.get("job_id")
        if job_id:
            try:
                from scheduler import remove_reminder
                await remove_reminder(job_id)
            except Exception as e:
                logger.warning("Failed to remove reminder %s: %s", job_id, e)
        try:
            await notify_user_work_day_closed(bot, apt["user_id"], date_str, apt["slot_time"])
        except Exception as e:
            logger.warning("Failed to notify user %d: %s", apt["user_id"], e)

    await callback.answer(f"✅ Закрыто. Отменено записей: {len(cancelled)}")
    await _show_day_detail(callback, date_str)


# ── Reopen work day ───────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm:day:reopen:"))
async def day_reopen(callback: CallbackQuery) -> None:
    """Reopen a closed work day."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]
    success = await db.add_work_day(date_str)
    if success:
        await callback.answer(f"✅ {format_date_display(date_str)} открыт заново")
    else:
        await callback.answer("Этот день уже открыт.")
    await _show_day_detail(callback, date_str)


# ── Add slots (from day detail) ──────────────────────────────────────

@router.callback_query(F.data.startswith("adm:day:add_slots:"))
async def day_add_slots(callback: CallbackQuery, state: FSMContext) -> None:
    """Start adding slots from the day detail view."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]

    wd = await db.get_work_day(date_str)
    if wd is None or wd["status"] != "open":
        await callback.answer("Рабочий день не найден или закрыт.", show_alert=True)
        return

    await state.update_data(add_slots_date=date_str, add_slots_wd_id=wd["id"])
    await state.set_state(AdminState.adding_slots_times)

    try:
        await callback.message.edit_text(
            f"📅 Дата: {format_date_display(date_str)}\n\n"
            "Введите время слотов через запятую.\n"
            "Пример: <code>10:00, 11:00, 12:00, 13:30</code>",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()

    await callback.bot.send_message(
        callback.from_user.id,
        "👇 Или нажмите 🔙 Назад, чтобы отменить.",
        reply_markup=back_reply_keyboard(),
    )


@router.message(AdminState.adding_slots_times)
async def enter_slots_times(message: Message, state: FSMContext) -> None:
    """Parse times and create slots."""
    data = await state.get_data()
    date_str = data.get("add_slots_date")
    wd_id = data.get("add_slots_wd_id")

    # ── Back button: return to day detail view ──────────────────────
    if message.text == "🔙 Назад":
        admin = await is_admin(message.from_user.id)
        # Restore main reply keyboard
        await message.answer("⬅️ Возврат к расписанию дня", reply_markup=main_reply_keyboard(is_admin=admin))
        if date_str:
            # Re-show the day detail view
            result = await _build_day_detail(date_str, message.from_user.id)
            if result:
                text, kb = result
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
        await state.clear()
        return

    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Операция отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    if date_str is None or wd_id is None:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("Ошибка: данные потеряны.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    raw = message.text.strip()
    time_pattern = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
    parts = [t.strip() for t in raw.split(",") if t.strip()]

    if not parts:
        await message.answer("Введите хотя бы одно время в формате HH:MM.")
        return

    valid_times: list[str] = []
    for p in parts:
        if not time_pattern.match(p):
            await message.answer(
                f"Некорректное время: <code>{escape_html(p)}</code>\nФормат: HH:MM (например, 10:00). Попробуйте снова.",
                parse_mode="HTML",
            )
            return
        valid_times.append(p)

    seen: set[str] = set()
    unique_times: list[str] = []
    for t in valid_times:
        if t not in seen:
            seen.add(t)
            unique_times.append(t)

    created = await db.add_slots(wd_id, date_str, unique_times)
    await state.clear()

    # ── After slot creation, restore main reply keyboard and re-show day detail view ─
    admin = await is_admin(message.from_user.id)
    await message.answer("⬅️ Возврат к расписанию дня", reply_markup=main_reply_keyboard(is_admin=admin))

    result = await _build_day_detail(date_str, message.from_user.id)
    if result:
        text, kb = result
        # Add slot creation result to the text
        if created:
            lines = text.split("\n")
            lines.insert(1, f"\n✅ Добавлено слотов: {len(created)}")
            text = "\n".join(lines)
        else:
            lines = text.split("\n")
            lines.insert(1, "\nВсе указанные слоты уже существуют.")
            text = "\n".join(lines)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ── Delete free slots (from day detail) ──────────────────────────────

@router.callback_query(F.data.startswith("adm:day:del_slots:"))
async def day_del_slots(callback: CallbackQuery) -> None:
    """Show free slots for deletion from the day detail view."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]
    free_slots = await db.get_slots(date_str, status="free")
    if not free_slots:
        await callback.answer("Нет свободных слотов.", show_alert=True)
        return
    try:
        await callback.message.edit_text(
            f"🗑 Свободные слоты на {format_date_display(date_str)}:",
            reply_markup=free_slots_keyboard(free_slots, callback_prefix="admin:do_del_slot", back_callback=f"adm:day:{date_str}"),
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("admin:do_del_slot:"))
async def do_delete_slot(callback: CallbackQuery) -> None:
    """Delete a free slot."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    try:
        slot_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    slot = await db.get_slot(slot_id)
    date_str = slot["date"] if slot else None

    success = await db.delete_free_slot(slot_id)
    if success:
        await callback.answer("✅ Слот удалён.")
    else:
        await callback.answer("Нельзя удалить занятый слот.", show_alert=True)
        return

    if date_str:
        await _show_day_detail(callback, date_str)


# ── Cancel appointment (from day detail) ─────────────────────────────

@router.callback_query(F.data.startswith("adm:day:cancel_apt:"))
async def day_cancel_apt(callback: CallbackQuery) -> None:
    """Show active appointments for cancellation from the day detail view."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    date_str = callback.data.split(":")[-1]
    apts = await db.get_appointments_by_date(date_str)
    if not apts:
        await callback.answer("Нет записей.", show_alert=True)
        return
    try:
        await callback.message.edit_text(
            f"❌ Записи на {format_date_display(date_str)}:",
            reply_markup=booked_slots_keyboard(apts, callback_prefix="admin:confirm_cancel_apt", back_callback=f"adm:day:{date_str}"),
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("admin:confirm_cancel_apt:"))
async def confirm_cancel_apt(callback: CallbackQuery) -> None:
    """Show confirmation for cancelling an appointment."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    try:
        apt_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    apt = await db.get_appointment(apt_id)
    if apt is None or apt["status"] != "active":
        await callback.answer("Запись не найдена или уже отменена.", show_alert=True)
        return

    slot = await db.get_slot(apt["slot_id"])
    date_str = slot["date"] if slot else None
    text = (
        "⚠️ Отменить запись?\n\n"
        f"👤 {escape_html(apt['name'])}\n"
        f"📱 {escape_html(apt['phone'])}\n"
        f"📅 {format_date_display(slot['date']) if slot else '?'}\n"
        f"⏰ {slot['time'] if slot else '?'}"
    )
    try:
        await callback.message.edit_text(
            text,
            reply_markup=confirm_action(
                callback_data_yes=f"admin:do_cancel_apt:{apt_id}",
                back_callback=f"adm:day:{date_str}" if date_str else "admin:calendar",
            ),
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("admin:do_cancel_apt:"))
async def do_cancel_apt(callback: CallbackQuery, bot: Bot) -> None:
    """Actually cancel the appointment."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    try:
        apt_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    apt = await db.get_appointment(apt_id)
    slot = await db.get_slot(apt["slot_id"]) if apt else None
    date_str = slot["date"] if slot else None

    admin_id = callback.from_user.id
    success, msg, job_id = await cancel_appointment_by_admin(apt_id, admin_id)
    if not success:
        await callback.answer(msg, show_alert=True)
        return

    if job_id:
        try:
            from scheduler import remove_reminder
            await remove_reminder(job_id)
        except Exception as e:
            logger.warning("Failed to remove reminder %s: %s", job_id, e)

    if apt and slot:
        try:
            await notify_user_cancellation(bot, apt["user_id"], slot["date"], slot["time"], by_admin=True)
        except Exception as e:
            logger.warning("Failed to notify user %d: %s", apt["user_id"], e)

    await callback.answer("✅ Запись отменена.")
    if date_str:
        await _show_day_detail(callback, date_str)


# ══════════════════════════════════════════════════════════════════════
#  ADMIN MANAGEMENT (owner only)
# ══════════════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:manage_admins")
async def manage_admins(callback: CallbackQuery) -> None:
    """Show admin management panel (owner only)."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец может управлять администраторами.", show_alert=True)
        return
    try:
        await callback.message.edit_text("👥 <b>Управление администраторами</b>", reply_markup=admin_manage(), parse_mode="HTML")
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data == "admin:add_admin")
async def add_admin_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start the add-admin FSM."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец может добавлять администраторов.", show_alert=True)
        return
    await state.set_state(AdminState.adding_admin)
    try:
        await callback.message.edit_text("Введите Telegram ID нового администратора:")
    except TelegramAPIError:
        await callback.answer()
    await callback.bot.send_message(callback.from_user.id, "👇 Или нажмите 🔙 Назад, чтобы отменить.", reply_markup=back_reply_keyboard())


@router.message(AdminState.adding_admin)
async def add_admin_enter_id(message: Message, state: FSMContext) -> None:
    """Process the entered admin ID."""
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Операция отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Операция отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    if not await is_owner(message.from_user.id):
        await state.clear()
        await message.answer("Только владелец может добавлять администраторов.")
        return
    raw = message.text.strip()
    try:
        new_admin_id = int(raw)
    except ValueError:
        await message.answer("Telegram ID должен быть числом. Попробуйте снова:")
        return
    if new_admin_id <= 0:
        await message.answer("Telegram ID должен быть положительным числом. Попробуйте снова:")
        return
    if new_admin_id == OWNER_ID:
        await state.clear()
        await message.answer("Владелец уже имеет права owner.", reply_markup=admin_manage())
        return
    success, msg = await add_admin(new_admin_id, message.from_user.id)
    await state.clear()
    admin = await is_admin(message.from_user.id)
    await message.answer(msg, reply_markup=main_reply_keyboard(is_admin=admin))


@router.callback_query(F.data == "admin:remove_admin")
async def remove_admin_list(callback: CallbackQuery) -> None:
    """Show list of admins for removal (owner only)."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец может удалять администраторов.", show_alert=True)
        return
    admins = await get_admins()
    removable = [a for a in admins if a["role"] != "owner"]
    if not removable:
        try:
            await callback.message.edit_text("Нет администраторов для удаления (только владелец).", reply_markup=admin_manage())
        except TelegramAPIError:
            await callback.answer()
        return
    try:
        await callback.message.edit_text("➖ Выберите администратора для удаления:", reply_markup=admin_list(removable))
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("admin:remove_admin_confirm:"))
async def remove_admin_confirm(callback: CallbackQuery) -> None:
    """Show confirmation for removing an admin."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец.", show_alert=True)
        return
    try:
        admin_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return
    if admin_id == OWNER_ID:
        await callback.answer("Нельзя удалить владельца.", show_alert=True)
        return
    try:
        await callback.message.edit_text(f"⚠️ Удалить администратора <code>{admin_id}</code>?", reply_markup=confirm_remove_admin(admin_id), parse_mode="HTML")
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("admin:do_remove_admin:"))
async def do_remove_admin(callback: CallbackQuery) -> None:
    """Actually remove the admin."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец.", show_alert=True)
        return
    try:
        admin_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return
    success, msg = await remove_admin(admin_id, callback.from_user.id)
    if success:
        await callback.answer(msg)
    else:
        await callback.answer(msg, show_alert=True)
        return
    try:
        await callback.message.edit_text(f"✅ Администратор {admin_id} удалён.", reply_markup=admin_manage())
    except TelegramAPIError:
        pass


@router.callback_query(F.data == "admin:list_admins")
async def list_admins(callback: CallbackQuery) -> None:
    """Show the list of all admins."""
    if not await is_owner(callback.from_user.id):
        await callback.answer("Только владелец.", show_alert=True)
        return
    admins = await get_admins()
    if not admins:
        try:
            await callback.message.edit_text("Список администраторов пуст.", reply_markup=admin_manage())
        except TelegramAPIError:
            await callback.answer()
        return
    lines = ["📋 <b>Список администраторов</b>\n"]
    for a in admins:
        role_label = "👑 Владелец" if a["role"] == "owner" else "🛡 Администратор"
        added_by = a.get("added_by", "—")
        lines.append(f"• {role_label}: <code>{a['user_id']}</code> (добавлен: {a['added_at']}, кем: {added_by})")
    text = "\n".join(lines)
    try:
        await callback.message.edit_text(text, reply_markup=admin_manage(), parse_mode="HTML")
    except TelegramAPIError:
        await callback.answer()


# ══════════════════════════════════════════════════════════════════════
#  EDIT PRICES
# ══════════════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:edit_prices")
async def edit_prices_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start editing prices."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    prices_text = await db.get_setting("prices_text")
    if prices_text is None:
        from config import PRICES
        lines = [f"{svc} — {price}" for svc, price in PRICES]
        prices_text = "\n".join(lines)
    await state.set_state(SettingsState.editing_prices)
    try:
        await callback.message.edit_text(
            "✏️ <b>Редактирование прайсов</b>\n\nТекущий прайс:\n"
            f"{escape_html(prices_text)}\n\n"
            "Отправьте новый текст прайса (каждая строка — одна услуга):\n<i>Формат: Услуга — Цена</i>",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()
    await callback.bot.send_message(callback.from_user.id, "👇 Или нажмите 🔙 Назад, чтобы отменить.", reply_markup=back_reply_keyboard())


@router.message(SettingsState.editing_prices)
async def edit_prices_input(message: Message, state: FSMContext) -> None:
    """Process the new prices text."""
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    prices_text = message.text.strip()
    if not prices_text:
        await message.answer("Прайс не может быть пустым. Попробуйте снова:")
        return
    await db.set_setting("prices_text", prices_text)
    await state.clear()
    admin = await is_admin(message.from_user.id)
    await message.answer(f"✅ Прайс обновлён!\n\n{escape_html(prices_text)}", reply_markup=main_reply_keyboard(is_admin=admin), parse_mode="HTML")


# ══════════════════════════════════════════════════════════════════════
#  EDIT PORTFOLIO URL
# ══════════════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:edit_portfolio")
async def edit_portfolio_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start editing portfolio URL."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    current_url = await db.get_setting("portfolio_url")
    if current_url is None:
        from config import PORTFOLIO_URL
        current_url = PORTFOLIO_URL
    await state.set_state(SettingsState.editing_portfolio)
    try:
        await callback.message.edit_text(
            f"✏️ <b>Редактирование портфолио</b>\n\nТекущая ссылка:\n<code>{escape_html(current_url)}</code>\n\nОтправьте новую ссылку на портфолио:",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()
    await callback.bot.send_message(callback.from_user.id, "👇 Или нажмите 🔙 Назад, чтобы отменить.", reply_markup=back_reply_keyboard())


@router.message(SettingsState.editing_portfolio)
async def edit_portfolio_input(message: Message, state: FSMContext) -> None:
    """Process the new portfolio URL."""
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    url = message.text.strip()
    if not url:
        await message.answer("Ссылка не может быть пустой. Попробуйте снова:")
        return
    await db.set_setting("portfolio_url", url)
    await state.clear()
    admin = await is_admin(message.from_user.id)
    await message.answer(f"✅ Ссылка на портфолио обновлена!\n\n<code>{escape_html(url)}</code>", reply_markup=main_reply_keyboard(is_admin=admin), parse_mode="HTML")


# ══════════════════════════════════════════════════════════════════════
#  BULK SCHEDULE
# ══════════════════════════════════════════════════════════════════════

@router.callback_query(F.data == "admin:bulk_schedule")
async def bulk_schedule_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start bulk schedule — pick month."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    await state.clear()
    try:
        await callback.message.edit_text(
            "📅 <b>Быстрое расписание</b>\n\nВыберите месяц:",
            reply_markup=bulk_schedule_start_keyboard(),
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("bulk:month:"))
async def bulk_month_selected(callback: CallbackQuery, state: FSMContext) -> None:
    """Month selected — now pick weekdays."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    year_month = callback.data.split(":")[-1]  # e.g. "2026-03"
    # Default: Mon-Fri selected
    await state.update_data(bulk_year_month=year_month, bulk_weekdays=[0, 1, 2, 3, 4])
    await state.set_state(BulkScheduleState.choosing_weekdays)
    try:
        await callback.message.edit_text(
            f"📅 <b>Быстрое расписание</b> — {year_month}\n\n"
            "Выберите дни недели (нажмите чтобы toggle):",
            reply_markup=weekdays_keyboard({0, 1, 2, 3, 4}, year_month),
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("bulk:wd:") & ~F.data.contains("wd_done:"))
async def bulk_toggle_weekday(callback: CallbackQuery, state: FSMContext) -> None:
    """Toggle a weekday on/off."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    parts = callback.data.split(":")
    # bulk:wd:N:YYYY-MM
    wd = int(parts[2])
    year_month = parts[3]
    data = await state.get_data()
    selected: set[int] = set(data.get("bulk_weekdays", []))
    if wd in selected:
        selected.remove(wd)
    else:
        selected.add(wd)
    await state.update_data(bulk_weekdays=list(selected))
    try:
        await callback.message.edit_reply_markup(
            reply_markup=weekdays_keyboard(selected, year_month),
        )
    except TelegramAPIError:
        await callback.answer()


@router.callback_query(F.data.startswith("bulk:wd_done:"))
async def bulk_weekdays_done(callback: CallbackQuery, state: FSMContext) -> None:
    """Weekdays selected — now enter time slots."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    data = await state.get_data()
    selected: list[int] = data.get("bulk_weekdays", [])
    year_month = data.get("bulk_year_month", "")
    if not selected:
        await callback.answer("Выберите хотя бы один день недели.", show_alert=True)
        return
    await state.set_state(BulkScheduleState.entering_slots)
    day_names = ", ".join(WEEKDAY_NAMES[i] for i in sorted(selected))
    try:
        await callback.message.edit_text(
            f"📅 <b>Быстрое расписание</b> — {year_month}\n"
            f"Дни: {escape_html(day_names)}\n\n"
            "Введите время слотов через запятую.\n"
            "Пример: <code>10:00, 11:00, 12:00, 13:00, 14:00, 15:00</code>",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()
    await callback.bot.send_message(
        callback.from_user.id,
        "👇 Или нажмите 🔙 Назад, чтобы отменить.",
        reply_markup=back_reply_keyboard(),
    )


@router.message(BulkScheduleState.entering_slots)
async def bulk_enter_slots(message: Message, state: FSMContext) -> None:
    """Parse time slots for bulk schedule and show confirmation."""
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Отменено.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    raw = message.text.strip()
    time_pattern = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
    parts = [t.strip() for t in raw.split(",") if t.strip()]
    if not parts:
        await message.answer("Введите хотя бы одно время в формате HH:MM.")
        return
    valid_times: list[str] = []
    for p in parts:
        if not time_pattern.match(p):
            await message.answer(f"Некорректное время: {escape_html(p)}. Формат: HH:MM.")
            return
        valid_times.append(p)
    unique_times = list(dict.fromkeys(valid_times))  # deduplicate preserving order

    data = await state.get_data()
    year_month = data.get("bulk_year_month", "")
    weekdays: list[int] = data.get("bulk_weekdays", [])

    # Calculate all dates in the month that match selected weekdays
    year = int(year_month.split("-")[0])
    month = int(year_month.split("-")[1])
    import calendar as cal_module
    from datetime import date
    _, num_days = cal_module.monthrange(year, month)
    today = date.today()
    target_dates: list[str] = []
    for d in range(1, num_days + 1):
        dt = date(year, month, d)
        # Python weekday(): Mon=0, Sun=6 — matches our 0=Mon convention
        if dt.weekday() in weekdays and dt >= today:
            target_dates.append(f"{year:04d}-{month:02d}-{d:02d}")

    if not target_dates:
        await message.answer("Нет подходящих дней в этом месяце (все прошли или не выбраны дни недели).")
        return

    await state.update_data(bulk_times=unique_times, bulk_dates=target_dates)
    await state.set_state(BulkScheduleState.confirming)

    day_names = ", ".join(WEEKDAY_NAMES[i] for i in sorted(weekdays))
    slots_text = ", ".join(unique_times)
    text = (
        f"📅 <b>Подтверждение</b>\n\n"
        f"Месяц: {escape_html(year_month)}\n"
        f"Дни недели: {escape_html(day_names)}\n"
        f"Количество дней: {len(target_dates)}\n"
        f"Слоты: {escape_html(slots_text)}\n\n"
        f"Будет создано рабочих дней и слотов.\n"
        "Подтвердить?"
    )
    kb = confirm_action(
        callback_data_yes="bulk:confirm",
        back_callback="admin:panel",
    )
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "bulk:confirm")
async def bulk_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    """Execute the bulk schedule creation."""
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет прав.", show_alert=True)
        return
    data = await state.get_data()
    target_dates: list[str] = data.get("bulk_dates", [])
    times: list[str] = data.get("bulk_times", [])
    if not target_dates or not times:
        await callback.answer("Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    total_wd = 0
    total_slots = 0
    for date_str in target_dates:
        wd = await db.get_work_day(date_str)
        if wd is None:
            success = await db.add_work_day(date_str)
            if success:
                total_wd += 1
            wd = await db.get_work_day(date_str)
        if wd and wd["status"] == "open":
            created = await db.add_slots(wd["id"], date_str, times)
            total_slots += len(created)

    await state.clear()
    await callback.answer("✅ Создано!", show_alert=False)
    try:
        await callback.message.edit_text(
            f"✅ <b>Быстрое расписание выполнено</b>\n\n"
            f"📅 Рабочих дней открыто: {total_wd}\n"
            f"⏰ Слотов добавлено: {total_slots}",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        await callback.answer()
