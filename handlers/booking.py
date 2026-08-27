"""Booking handler — FSM-driven booking flow with calendar grid."""

import logging

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramAPIError

import database as db
from states.booking import BookingState, AdminState
from keyboards.user import (
    main_reply_keyboard,
    back_reply_keyboard,
    booking_confirmation,
    subscription_required,
)
from keyboards.calendar import build_calendar_grid, available_time_slots_keyboard
from services.booking import (
    get_available_dates,
    get_available_slots,
    book_appointment,
    get_user_booking_info,
)
from services.notifications import (
    notify_admins_new_booking,
    notify_user_booking_confirmed,
)
from middlewares.subscription import is_subscribed
from services.admins import is_admin
from config import CHANNEL_LINK
from utils.dates import (
    now_tz,
    format_date_display,
    escape_html,
    is_past_datetime,
)

logger = logging.getLogger(__name__)

router = Router()


# ── /cancel ───────────────────────────────────────────────────────────

@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    """Cancel the current FSM process."""
    current = await state.get_state()
    if current is None:
        await message.answer("Нет активного процесса для отмены.")
        return
    await state.clear()
    admin = await is_admin(message.from_user.id)
    await message.answer("❌ Процесс отменён.", reply_markup=main_reply_keyboard(is_admin=admin))


# ── Helper: show the booking calendar ─────────────────────────────────

async def _show_booking_calendar(
    target: CallbackQuery | Message,
    state: FSMContext,
    year: int | None = None,
    month: int | None = None,
) -> None:
    """Show (or re-show) the booking calendar for the given month."""
    now = now_tz()
    y = year or now.year
    m = month or now.month

    available = await get_available_dates()
    available_set = set(available)

    # Fetch day info for status indicators (🟢🔴🟡)
    import calendar as cal_module
    _, num_days = cal_module.monthrange(y, m)
    month_dates = [f"{y:04d}-{m:02d}-{d:02d}" for d in range(1, num_days + 1)]
    summaries = await db.get_day_summaries(month_dates)

    kb = build_calendar_grid(
        year=y,
        month=m,
        available_dates=available_set,
        date_callback_prefix="book:cd",
        nav_mode="book",
        back_callback=None,
        day_info=summaries,
    )

    await state.set_state(BookingState.choosing_date)

    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text("📅 Выберите дату:", reply_markup=kb)
            await target.answer()
        except TelegramAPIError:
            await target.answer()
    else:
        await target.answer("📅 Выберите дату:", reply_markup=kb)


# ── Calendar navigation is handled by handlers/admin.py ───────────────
# (admin_router is registered first, so its cal:prev/cal:next/cal:noop
#  handlers catch these callbacks for both booking and admin modes)


# ── Date selection (booking) ──────────────────────────────────────────

@router.callback_query(BookingState.choosing_date, F.data.startswith("book:cd:"))
async def select_date(callback: CallbackQuery, state: FSMContext) -> None:
    """User selected a date from the calendar — show time slots."""
    date_str = callback.data.split(":")[-1]

    # Verify the date still has free slots (callback security)
    slots = await get_available_slots(date_str)
    if not slots:
        await callback.answer("На эту дату нет свободных слотов.", show_alert=True)
        return

    await state.update_data(selected_date=date_str)
    await state.set_state(BookingState.choosing_time)

    try:
        await callback.message.edit_text(
            f"📅 Дата: {format_date_display(date_str)}\n⏰ Выберите время:",
            reply_markup=available_time_slots_keyboard(slots),
        )
    except TelegramAPIError:
        await callback.answer()


# ── Back from time slots to calendar ──────────────────────────────────

@router.callback_query(BookingState.choosing_time, F.data == "book:back_date")
async def back_to_dates(callback: CallbackQuery, state: FSMContext) -> None:
    """Go back to the calendar."""
    await _show_booking_calendar(callback, state)


# ── Time slot selection ───────────────────────────────────────────────

@router.callback_query(BookingState.choosing_time, F.data.startswith("book:slot:"))
async def select_time(callback: CallbackQuery, state: FSMContext) -> None:
    """User selected a time slot — ask for name."""
    try:
        slot_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    # Verify slot still exists and is free (callback security)
    slot = await db.get_slot(slot_id)
    if slot is None or slot["status"] != "free":
        await callback.answer("Этот слот уже занят. Выберите другое время.", show_alert=True)
        return

    await state.update_data(selected_slot_id=slot_id)
    await state.set_state(BookingState.entering_name)

    try:
        await callback.message.edit_text(
            "👤 Введите ваше имя:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
        )
    except TelegramAPIError:
        await callback.answer()

    # Show 🔙 Назад reply button for text input
    await callback.bot.send_message(
        callback.from_user.id,
        "👇 Или нажмите 🔙 Назад, чтобы отменить.",
        reply_markup=back_reply_keyboard(),
    )


# ── Name input ────────────────────────────────────────────────────────

@router.message(BookingState.entering_name)
async def enter_name(message: Message, state: FSMContext) -> None:
    """User entered their name — ask for phone."""
    # Check for back button
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Запись отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    # Check for other reply-button presses (interrupt FSM)
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Запись отменена. Нажмите кнопку ещё раз.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    name = message.text.strip()
    if not name or len(name) > 100:
        await message.answer("Пожалуйста, введите корректное имя (до 100 символов).")
        return

    await state.update_data(entered_name=name)
    await state.set_state(BookingState.entering_phone)
    await message.answer("📱 Введите ваш номер телефона:")


# ── Phone input ───────────────────────────────────────────────────────

@router.message(BookingState.entering_phone)
async def enter_phone(message: Message, state: FSMContext) -> None:
    """User entered their phone — validate, normalise, and show confirmation."""
    # Check for back button
    if message.text == "🔙 Назад":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Запись отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    # Check for other reply-button presses
    if message.text in {"💅 Записаться", "📅 Мои записи", "💰 Прайсы", "📸 Портфолио", "⚙️ Настройки"}:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("❌ Запись отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    # ── Validate & normalise phone number ────────────────────────────
    from utils.phone import normalize_phone

    phone, phone_error = normalize_phone(message.text)
    if phone_error:
        await message.answer(
            f"📱 {phone_error}\n\nПопробуйте снова (например: +7 963 123-45-67):"
        )
        return

    data = await state.get_data()
    slot_id = data.get("selected_slot_id")
    if slot_id is None:
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer("Ошибка: данные потеряны. Начните заново.", reply_markup=main_reply_keyboard(is_admin=admin))
        return

    # Re-verify slot is still free
    slot = await db.get_slot(slot_id)
    if slot is None or slot["status"] != "free":
        await state.clear()
        admin = await is_admin(message.from_user.id)
        await message.answer(
            "Этот слот уже заняли. Выберите другое время.",
            reply_markup=main_reply_keyboard(is_admin=admin),
        )
        return

    await state.update_data(entered_phone=phone)
    await state.set_state(BookingState.confirmation)

    text = (
        "📋 <b>Подтверждение записи</b>\n\n"
        f"📅 Дата: {escape_html(format_date_display(slot['date']))}\n"
        f"⏰ Время: {escape_html(slot['time'])}\n"
        f"👤 Имя: {escape_html(data['entered_name'])}\n"
        f"📱 Телефон: {escape_html(phone)}\n\n"
        "Всё верно?"
    )
    await message.answer(text, reply_markup=booking_confirmation(), parse_mode="HTML")


# ── Booking confirmation ──────────────────────────────────────────────

@router.callback_query(BookingState.confirmation, F.data == "book:confirm")
async def confirm_booking(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """User confirmed the booking — create appointment atomically."""
    data = await state.get_data()
    slot_id = data.get("selected_slot_id")
    name = data.get("entered_name", "")
    phone = data.get("entered_phone", "")
    user_id = callback.from_user.id

    if slot_id is None:
        await state.clear()
        try:
            await callback.message.edit_text(
                "Ошибка: данные потеряны. Начните заново.",
            )
        except TelegramAPIError:
            await callback.answer()
        return

    # Atomic booking
    appointment_id, message_text = await book_appointment(
        slot_id, user_id, name, phone
    )

    if appointment_id is None:
        await state.clear()
        try:
            await callback.message.edit_text(f"❌ {message_text}")
        except TelegramAPIError:
            await callback.answer(message_text, show_alert=True)
        return

    # Get slot info for notifications and reminder
    slot = await db.get_slot(slot_id)
    date_str = slot["date"]
    time_str = slot["time"]

    # Schedule reminder
    try:
        from scheduler import add_reminder
        job_id = await add_reminder(bot, appointment_id, user_id, date_str, time_str)
        if job_id:
            await db.update_appointment_job_id(appointment_id, job_id)
    except Exception as e:
        logger.warning("Failed to schedule reminder for appointment %d: %s", appointment_id, e)

    # Clear FSM
    await state.clear()

    # Restore main reply keyboard
    admin = await is_admin(user_id)
    try:
        await callback.message.edit_text(
            f"✅ {message_text}\n\n"
            f"📅 Дата: {format_date_display(date_str)}\n"
            f"⏰ Время: {time_str}",
        )
    except TelegramAPIError:
        await callback.answer("Запись создана!", show_alert=True)

    # Send main keyboard back
    await callback.bot.send_message(
        user_id,
        "Выберите действие:",
        reply_markup=main_reply_keyboard(is_admin=admin),
    )

    # Notify admins (non-blocking)
    try:
        user = await db.get_or_create_user(user_id, callback.from_user.username)
        await notify_admins_new_booking(bot, date_str, time_str, name, phone, user_id, username=user.get("username"))
    except Exception as e:
        logger.warning("Failed to notify admins: %s", e)

    # Send direct confirmation message
    try:
        await notify_user_booking_confirmed(bot, user_id, date_str, time_str)
    except Exception as e:
        logger.warning("Failed to send booking confirmation to user %d: %s", user_id, e)


# ── Booking cancellation (within FSM) ─────────────────────────────────

@router.callback_query(BookingState.confirmation, F.data == "book:cancel")
async def cancel_booking_fsm(callback: CallbackQuery, state: FSMContext) -> None:
    """User cancelled during the booking flow."""
    await state.clear()
    admin = await is_admin(callback.from_user.id)
    try:
        await callback.message.edit_text("❌ Запись отменена.")
    except TelegramAPIError:
        await callback.answer()

    # Restore main reply keyboard
    await callback.bot.send_message(
        callback.from_user.id,
        "Выберите действие:",
        reply_markup=main_reply_keyboard(is_admin=admin),
    )
