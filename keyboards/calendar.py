"""Calendar grid keyboard — monthly view with weekday headers, navigation, and day-status indicators."""

import calendar
from datetime import date, timedelta

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

MONTH_NAMES = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}

WEEKDAY_HEADERS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def build_calendar_grid(
    year: int,
    month: int,
    available_dates: set[str],
    date_callback_prefix: str,
    nav_mode: str,
    back_callback: str | None = None,
    day_info: dict[str, dict] | None = None,
    all_clickable: bool = False,
) -> InlineKeyboardMarkup:
    """Build a monthly calendar grid as an inline keyboard.

    Args:
        year: Year (e.g. 2026)
        month: Month (1-12)
        available_dates: Set of 'YYYY-MM-DD' strings that are selectable
        date_callback_prefix: Prefix for date-selection callbacks
        nav_mode: Mode identifier embedded in navigation callbacks
        back_callback: Optional callback for the back button
        day_info: Optional dict mapping 'YYYY-MM-DD' to status dict with keys:
            is_work_day, work_day_status, has_free_slots, has_bookings, etc.
        all_clickable: If True, all future dates are clickable (admin mode)
    """
    buttons: list[list[InlineKeyboardButton]] = []

    # ── Header row: <<  [Month Year]  >> ──────────────────────────────
    month_name = MONTH_NAMES.get(month, str(month))
    header_text = f"{month_name} {year}"

    prev_month = month - 1 if month > 1 else 12
    prev_year = year if month > 1 else year - 1
    next_month = month + 1 if month < 12 else 1
    next_year = year if month < 12 else year + 1

    buttons.append([
        InlineKeyboardButton(
            text="◀",
            callback_data=f"cal:prev:{prev_year:04d}-{prev_month:02d}:{nav_mode}",
        ),
        InlineKeyboardButton(text=header_text, callback_data="cal:noop"),
        InlineKeyboardButton(
            text="▶",
            callback_data=f"cal:next:{next_year:04d}-{next_month:02d}:{nav_mode}",
        ),
    ])

    # ── Weekday header row ─────────────────────────────────────────────
    buttons.append([
        InlineKeyboardButton(text=d, callback_data="cal:noop")
        for d in WEEKDAY_HEADERS
    ])

    # ── Date grid ──────────────────────────────────────────────────────
    first_weekday, num_days = calendar.monthrange(year, month)
    today = date.today()

    week_row: list[int | None] = [None] * first_weekday
    for day_num in range(1, num_days + 1):
        week_row.append(day_num)
        if len(week_row) == 7:
            buttons.append(
                _build_date_row(week_row, year, month, available_dates,
                                date_callback_prefix, today,
                                day_info, all_clickable)
            )
            week_row = []

    # Pad the last row
    if week_row:
        week_row.extend([None] * (7 - len(week_row)))
        buttons.append(
            _build_date_row(week_row, year, month, available_dates,
                            date_callback_prefix, today,
                            day_info, all_clickable)
        )

    # ── Legend row ─────────────────────────────────────────────────────
    if day_info:
        buttons.append([
            InlineKeyboardButton(
                text="🟢свободно 🔴занято 🟡нет слотов ⬛закрыт",
                callback_data="cal:noop",
            )
        ])

    # ── Back button ────────────────────────────────────────────────────
    if back_callback:
        buttons.append([
            InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _build_date_row(
    week_row: list[int | None],
    year: int,
    month: int,
    available_dates: set[str],
    callback_prefix: str,
    today: date,
    day_info: dict[str, dict] | None,
    all_clickable: bool,
) -> list[InlineKeyboardButton]:
    """Build one row (7 cells) of the calendar grid."""
    row: list[InlineKeyboardButton] = []
    for day_num in week_row:
        if day_num is None:
            row.append(InlineKeyboardButton(text="·", callback_data="cal:noop"))
            continue

        date_str = f"{year:04d}-{month:02d}-{day_num:02d}"
        d = date(year, month, day_num)
        is_today = (d == today)

        # Build text with status indicators
        info = day_info.get(date_str) if day_info else None
        if info:
            text = _day_text_with_status(day_num, is_today, info)
        elif is_today:
            text = _underline(str(day_num))
        else:
            text = str(day_num)

        # Determine callback
        if date_str in available_dates:
            cb = f"{callback_prefix}:{date_str}"
        elif all_clickable and d >= today:
            cb = f"{callback_prefix}:{date_str}"
        elif d < today:
            cb = "cal:past"
        else:
            cb = "cal:na"

        row.append(InlineKeyboardButton(text=text, callback_data=cb))
    return row


def _underline(text: str) -> str:
    """Apply Unicode combining low line (U+0332) to each character for underline effect.

    A zero-width space is appended to prevent the trailing combining character
    from extending the underline into empty space after the last digit.
    """
    COMBINING_LOW_LINE = "\u0332"
    ZW_SPACE = "\u200B"
    return COMBINING_LOW_LINE.join(text) + COMBINING_LOW_LINE + ZW_SPACE


def _day_text_with_status(day_num: int, is_today: bool, info: dict) -> str:
    """Generate button text with status emoji indicators.

    Indicators:
      🟢  work day open, has free slots
      🔴  work day open, fully booked
      🟡  work day open, no slots added yet
      ⬛  work day closed
      Today's date is shown with an underline (e.g. 1̲5̲)
    """
    is_wd = info.get("is_work_day", False)
    wd_status = info.get("work_day_status")
    has_free = info.get("has_free_slots", False)
    has_bookings = info.get("has_bookings", False)

    if not is_wd:
        emoji = ""
    elif wd_status == "closed":
        emoji = "⬛"
    elif has_free:
        emoji = "🟢"
    elif has_bookings:
        emoji = "🔴"
    else:
        emoji = "🟡"

    if is_today:
        day_str = _underline(str(day_num))
        return f"{emoji}{day_str}" if emoji else day_str
    else:
        return f"{emoji}{day_num}" if emoji else str(day_num)


# ── Time-slot keyboard ────────────────────────────────────────────────

def available_time_slots_keyboard(
    slots: list[dict],
    cols: int = 3,
) -> InlineKeyboardMarkup:
    """Inline keyboard showing available time slots for a date."""
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for s in slots:
        row.append(
            InlineKeyboardButton(
                text=s["time"],
                callback_data=f"book:slot:{s['id']}",
            )
        )
        if len(row) == cols:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append(
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="book:back_date")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)
