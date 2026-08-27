"""Admin-facing inline keyboards."""

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def admin_panel(is_owner: bool) -> InlineKeyboardMarkup:
    """Main admin/settings panel keyboard."""
    buttons: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="📅 Календарь", callback_data="admin:calendar")],
        [InlineKeyboardButton(text="📅 Быстрое расписание", callback_data="admin:bulk_schedule")],
        [InlineKeyboardButton(text="✏️ Изменить прайсы", callback_data="admin:edit_prices")],
        [InlineKeyboardButton(text="✏️ Изменить портфолио", callback_data="admin:edit_portfolio")],
    ]
    if is_owner:
        buttons.append([InlineKeyboardButton(text="👥 Администраторы", callback_data="admin:manage_admins")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:back")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def admin_manage() -> InlineKeyboardMarkup:
    """Admin management panel (owner only)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить администратора", callback_data="admin:add_admin")],
            [InlineKeyboardButton(text="➖ Удалить администратора", callback_data="admin:remove_admin")],
            [InlineKeyboardButton(text="📋 Список администраторов", callback_data="admin:list_admins")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin:panel")],
        ]
    )


def admin_list(admins: list[dict]) -> InlineKeyboardMarkup:
    """List of admins for the remove-admin flow."""
    buttons: list[list[InlineKeyboardButton]] = []
    for a in admins:
        role_label = "👑" if a["role"] == "owner" else "🛡"
        buttons.append(
            [InlineKeyboardButton(text=f"{role_label} {a['user_id']}", callback_data=f"admin:remove_admin_confirm:{a['user_id']}")]
        )
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="admin:manage_admins")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def confirm_remove_admin(user_id: int) -> InlineKeyboardMarkup:
    """Confirmation keyboard for removing an admin."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"admin:do_remove_admin:{user_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="admin:manage_admins")],
        ]
    )


def confirm_action(callback_data_yes: str, back_callback: str) -> InlineKeyboardMarkup:
    """Generic confirm/cancel keyboard."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=callback_data_yes)],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=back_callback)],
        ]
    )


def day_detail_keyboard(
    date_str: str,
    is_work_day: bool,
    work_day_status: str | None,
    has_free_slots: bool,
    has_bookings: bool,
    is_owner: bool,
) -> InlineKeyboardMarkup:
    """Keyboard for the admin day detail view."""
    buttons: list[list[InlineKeyboardButton]] = []

    if not is_work_day:
        buttons.append([InlineKeyboardButton(text="➕ Открыть рабочий день", callback_data=f"adm:day:open:{date_str}")])
    elif work_day_status == "open":
        buttons.append([InlineKeyboardButton(text="➕ Добавить слоты", callback_data=f"adm:day:add_slots:{date_str}")])
        if has_free_slots:
            buttons.append([InlineKeyboardButton(text="🗑 Удалить свободный слот", callback_data=f"adm:day:del_slots:{date_str}")])
        if has_bookings:
            buttons.append([InlineKeyboardButton(text="❌ Отменить запись", callback_data=f"adm:day:cancel_apt:{date_str}")])
        buttons.append([InlineKeyboardButton(text="🔒 Закрыть рабочий день", callback_data=f"adm:day:close:{date_str}")])
    elif work_day_status == "closed":
        buttons.append([InlineKeyboardButton(text="🔓 Открыть заново", callback_data=f"adm:day:reopen:{date_str}")])

    buttons.append([InlineKeyboardButton(text="⬅️ К календарю", callback_data="admin:calendar")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def free_slots_keyboard(
    slots: list[dict],
    callback_prefix: str,
    back_callback: str = "admin:calendar",
    cols: int = 3,
) -> InlineKeyboardMarkup:
    """Keyboard showing free slots for deletion."""
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for s in slots:
        row.append(InlineKeyboardButton(text=s["time"], callback_data=f"{callback_prefix}:{s['id']}"))
        if len(row) == cols:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def booked_slots_keyboard(
    appointments: list[dict],
    callback_prefix: str,
    back_callback: str = "admin:calendar",
) -> InlineKeyboardMarkup:
    """Keyboard showing booked slots for admin cancellation."""
    buttons: list[list[InlineKeyboardButton]] = []
    for apt in appointments:
        label = f"{apt['slot_time']} — {apt['name']}, {apt['phone']}"
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"{callback_prefix}:{apt['id']}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ── Bulk schedule keyboards ────────────────────────────────────────────

WEEKDAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def bulk_schedule_start_keyboard() -> InlineKeyboardMarkup:
    """Month selection for bulk schedule."""
    from datetime import date
    from keyboards.calendar import MONTH_NAMES
    today = date.today()
    buttons: list[list[InlineKeyboardButton]] = []
    for i in range(4):  # current + 3 months
        m = today.month + i
        y = today.year
        if m > 12:
            m -= 12
            y += 1
        label = f"{MONTH_NAMES.get(m, str(m))} {y}"
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"bulk:month:{y:04d}-{m:02d}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="admin:panel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def weekdays_keyboard(selected: set[int], year_month: str) -> InlineKeyboardMarkup:
    """Toggle weekday selection. selected = set of weekday ints (0=Mon..6=Sun)."""
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for i, name in enumerate(WEEKDAY_NAMES):
        label = f"✅ {name}" if i in selected else name
        row.append(InlineKeyboardButton(text=label, callback_data=f"bulk:wd:{i}:{year_month}"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="✅ Далее", callback_data=f"bulk:wd_done:{year_month}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="admin:panel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
