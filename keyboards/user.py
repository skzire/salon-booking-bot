"""User-facing keyboards — both reply (bottom bar) and inline."""

from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
)


# ── Reply keyboard (persistent bottom bar) ────────────────────────────

def main_reply_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    """Bottom menu — always visible.

    The ⚙️ Настройки button appears only if the user has admin rights.
    """
    rows = [
        [
            KeyboardButton(text="💅 Записаться"),
            KeyboardButton(text="📅 Мои записи"),
        ],
        [
            KeyboardButton(text="💰 Прайсы"),
            KeyboardButton(text="📸 Портфолио"),
        ],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Настройки")])

    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        persistent=True,
    )


def back_reply_keyboard() -> ReplyKeyboardMarkup:
    """Reply keyboard with a single 🔙 Назад button.

    Shown during FSM text-input states (entering name, phone, admin ID, etc.)
    so the user can cancel and return to the main menu.
    """
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔙 Назад")]],
        resize_keyboard=True,
        persistent=True,
    )


# ── Inline keyboards ──────────────────────────────────────────────────

def subscription_required(channel_link: str) -> InlineKeyboardMarkup:
    """Keyboard shown when user is not subscribed to the channel."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Подписаться", url=channel_link)],
            [InlineKeyboardButton(text="✅ Проверить подписку", callback_data="sub:check")],
        ]
    )


def my_bookings(booking_info: dict | None) -> InlineKeyboardMarkup:
    """Keyboard for the 'My bookings' view."""
    buttons: list[list[InlineKeyboardButton]] = []
    if booking_info:
        buttons.append(
            [
                InlineKeyboardButton(
                    text="❌ Отменить запись",
                    callback_data=f"my:cancel:{booking_info['appointment_id']}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else InlineKeyboardMarkup(inline_keyboard=[])


def booking_confirmation() -> InlineKeyboardMarkup:
    """Keyboard for the booking confirmation step."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data="book:confirm")],
            [InlineKeyboardButton(text="❌ Отменить", callback_data="book:cancel")],
        ]
    )
