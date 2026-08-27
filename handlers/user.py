"""User-facing handlers: /start, reply-keyboard menu, prices, portfolio, my bookings."""

import logging

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramAPIError

import database as db
from config import PRICES, PORTFOLIO_URL
from keyboards.user import main_reply_keyboard, subscription_required, my_bookings
from services.booking import get_user_booking_info, cancel_user_appointment
from services.notifications import notify_user_cancellation
from services.admins import is_admin, is_owner
from utils.dates import format_date_display, escape_html

logger = logging.getLogger(__name__)

router = Router()

# ── Set of reply-button texts (used to detect menu presses during FSM) ─
REPLY_BUTTONS = {
    "💅 Записаться",
    "📅 Мои записи",
    "💰 Прайсы",
    "📸 Портфолио",
    "⚙️ Настройки",
    "🔙 Назад",
}


# ── /start ────────────────────────────────────────────────────────────

@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    """Handle /start — show welcome + reply keyboard."""
    await db.get_or_create_user(message.from_user.id, message.from_user.username)
    admin = await is_admin(message.from_user.id)
    await message.answer(
        "Добро пожаловать! 💅\nВыберите действие:",
        reply_markup=main_reply_keyboard(is_admin=admin),
    )


# ── 🔙 Назад — universal back button ─────────────────────────────────

@router.message(F.text == "🔙 Назад")
async def reply_back(message: Message, state: FSMContext) -> None:
    """Universal back button — clear FSM state and return to main menu."""
    current = await state.get_state()
    await state.clear()
    admin = await is_admin(message.from_user.id)
    if current is not None:
        await message.answer("❌ Операция отменена.", reply_markup=main_reply_keyboard(is_admin=admin))
    else:
        await message.answer("Выберите действие:", reply_markup=main_reply_keyboard(is_admin=admin))


# ── Reply-keyboard handlers ───────────────────────────────────────────

@router.message(F.text == "💅 Записаться")
async def reply_book(message: Message, state: FSMContext, bot: Bot) -> None:
    """Start booking flow from reply keyboard."""
    await state.clear()
    user_id = message.from_user.id
    await db.get_or_create_user(user_id, message.from_user.username)

    # Check subscription
    from middlewares.subscription import is_subscribed
    from config import CHANNEL_LINK
    if not await is_subscribed(bot, user_id):
        await message.answer(
            "Для записи необходимо подписаться на канал.",
            reply_markup=subscription_required(CHANNEL_LINK),
        )
        return

    # Check for existing active appointment
    info = await get_user_booking_info(user_id)
    if info:
        await message.answer(
            "У вас уже есть активная запись:\n\n"
            f"📅 Дата: {escape_html(format_date_display(info['date']))}\n"
            f"⏰ Время: {escape_html(info['time'])}\n"
            f"👤 Имя: {escape_html(info['name'])}\n"
            f"📱 Телефон: {escape_html(info['phone'])}",
            parse_mode="HTML",
        )
        return

    # Show calendar with day status indicators
    from services.booking import get_available_dates
    from keyboards.calendar import build_calendar_grid
    from utils.dates import now_tz
    from states.booking import BookingState
    import calendar as cal_module

    available = await get_available_dates()
    now = now_tz()
    available_set = set(available)

    # Fetch day info for status indicators (🟢🔴🟡)
    y, m = now.year, now.month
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
    await message.answer("📅 Выберите дату:", reply_markup=kb)


@router.message(F.text == "📅 Мои записи")
async def reply_my_bookings(message: Message) -> None:
    """Show user's active booking."""
    user_id = message.from_user.id
    info = await get_user_booking_info(user_id)

    if info is None:
        await message.answer("У вас нет активных записей.")
        return

    text = (
        "📅 <b>Ваша запись</b>\n\n"
        f"📅 Дата: {escape_html(format_date_display(info['date']))}\n"
        f"⏰ Время: {escape_html(info['time'])}\n"
        f"👤 Имя: {escape_html(info['name'])}\n"
        f"📱 Телефон: {escape_html(info['phone'])}"
    )
    await message.answer(text, reply_markup=my_bookings(info), parse_mode="HTML")


@router.message(F.text == "💰 Прайсы")
async def reply_prices(message: Message) -> None:
    """Show prices — read from DB settings, fall back to config."""
    prices_text = await db.get_setting("prices_text")
    if prices_text:
        await message.answer(
            f"💅 <b>Прайс</b>\n\n{escape_html(prices_text)}",
            parse_mode="HTML",
        )
    else:
        # Fallback to config
        lines = ["💅 <b>Прайс</b>\n"]
        for service, price in PRICES:
            lines.append(f"{escape_html(service)} — {escape_html(price)}")
        await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(F.text == "📸 Портфолио")
async def reply_portfolio(message: Message) -> None:
    """Show portfolio link — read from DB settings, fall back to config."""
    portfolio_url = await db.get_setting("portfolio_url")
    if not portfolio_url:
        portfolio_url = PORTFOLIO_URL
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📸 Смотреть портфолио", url=portfolio_url)],
        ]
    )
    await message.answer(
        "📸 <b>Портфолио</b>\n\nПосмотрите наши работы по ссылке ниже.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(F.text == "⚙️ Настройки")
async def reply_settings(message: Message) -> None:
    """Open settings/admin panel (or deny)."""
    if not await is_admin(message.from_user.id):
        await message.answer("У вас нет прав администратора.")
        return
    from keyboards.admin import admin_panel
    owner = await is_owner(message.from_user.id)
    await message.answer("⚙️ <b>Настройки</b>", reply_markup=admin_panel(owner), parse_mode="HTML")


# ── Menu:back callback (from admin panel ⬅️ Назад inline button) ──────

@router.callback_query(F.data == "menu:back")
async def menu_back(callback: CallbackQuery) -> None:
    """Return to main menu from an inline back button."""
    admin = await is_admin(callback.from_user.id)
    try:
        await callback.message.edit_text("Выберите действие:")
    except TelegramAPIError:
        await callback.answer()
    # Restore main reply keyboard
    await callback.bot.send_message(
        callback.from_user.id,
        "⬅️ Возврат в главное меню.",
        reply_markup=main_reply_keyboard(is_admin=admin),
    )


# ── Cancel own booking (callback) ─────────────────────────────────────

@router.callback_query(F.data.startswith("my:cancel:"))
async def cancel_my_booking(callback: CallbackQuery, bot: Bot) -> None:
    """Cancel the user's own active appointment."""
    user_id = callback.from_user.id
    try:
        appointment_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка.", show_alert=True)
        return

    success, message_text, job_id = await cancel_user_appointment(appointment_id, user_id)
    if not success:
        await callback.answer(message_text, show_alert=True)
        return

    # Remove scheduler reminder job
    if job_id:
        try:
            from scheduler import remove_reminder
            await remove_reminder(job_id)
        except Exception as e:
            logger.warning("Failed to remove reminder job %s: %s", job_id, e)

    # Notify user about cancellation
    apt = await db.get_appointment(appointment_id)
    if apt:
        slot = await db.get_slot(apt["slot_id"])
        if slot:
            await notify_user_cancellation(
                bot, user_id, slot["date"], slot["time"], by_admin=False
            )

    try:
        await callback.message.edit_text("❌ Ваша запись отменена.")
    except TelegramAPIError:
        await callback.answer("Запись отменена.")


# ── Subscription check callback ──────────────────────────────────────

@router.callback_query(F.data == "sub:check")
async def check_subscription(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """User pressed 'Проверить подписку'."""
    from middlewares.subscription import is_subscribed
    user_id = callback.from_user.id
    if await is_subscribed(bot, user_id):
        await callback.answer("Вы подписаны! ✅", show_alert=True)
        # Re-enter booking flow — send a synthetic start
        await callback.message.answer(
            "Теперь нажмите 💅 Записаться внизу, чтобы выбрать дату.",
        )
    else:
        await callback.answer("Вы ещё не подписаны на канал.", show_alert=True)
