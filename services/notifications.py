"""Notification service.

Sends messages to admins and channel on new bookings, cancellations, etc.
Each recipient is handled independently — a failure for one does not
block the others.
"""

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

import database as db
from config import CHANNEL_POST_ID
from utils.dates import format_date_display, escape_html

logger = logging.getLogger(__name__)


async def notify_admins_new_booking(
    bot: Bot,
    date: str,
    time: str,
    name: str,
    phone: str,
    user_id: int,
    username: str | None = None,
) -> None:
    """Send a new-booking notification to all admins and the channel."""
    user_link = f"@{username}" if username else f'<a href="tg://user?id={user_id}">{user_id}</a>'
    text = (
        "💅 <b>Новая запись</b>\n\n"
        f"📅 Дата: {escape_html(format_date_display(date))}\n"
        f"⏰ Время: {escape_html(time)}\n"
        f"👤 Имя: {escape_html(name)}\n"
        f"📱 Телефон: {escape_html(phone)}\n"
        f"🆔 {user_link}"
    )

    # Notify all admins from DB
    admins = await db.get_admins()
    for admin in admins:
        try:
            await bot.send_message(chat_id=admin["user_id"], text=text, parse_mode="HTML")
        except TelegramAPIError as e:
            logger.warning("Failed to notify admin %d: %s", admin["user_id"], e)
        except Exception as e:
            logger.warning("Unexpected error notifying admin %d: %s", admin["user_id"], e)

    # Notify channel
    try:
        await bot.send_message(chat_id=CHANNEL_POST_ID, text=text, parse_mode="HTML")
    except TelegramAPIError as e:
        logger.warning("Failed to notify channel %s: %s", CHANNEL_POST_ID, e)
    except Exception as e:
        logger.warning("Unexpected error notifying channel: %s", e)


async def notify_user_booking_confirmed(
    bot: Bot,
    user_id: int,
    date: str,
    time: str,
) -> None:
    """Send booking confirmation to the user."""
    text = (
        "✅ <b>Вы записаны на маникюр!</b>\n\n"
        f"📅 Дата: {escape_html(format_date_display(date))}\n"
        f"⏰ Время: {escape_html(time)}\n\n"
        "Если нужно отменить запись, нажмите «📅 Мои записи» в главном меню."
    )
    try:
        await bot.send_message(chat_id=user_id, text=text, parse_mode="HTML")
    except TelegramAPIError as e:
        logger.warning("Failed to send confirmation to user %d: %s", user_id, e)


async def notify_user_cancellation(
    bot: Bot,
    user_id: int,
    date: str,
    time: str,
    by_admin: bool = False,
) -> None:
    """Notify the user that their appointment was cancelled."""
    if by_admin:
        text = (
            "❌ <b>Ваша запись отменена мастером</b>\n\n"
            f"📅 Дата: {escape_html(format_date_display(date))}\n"
            f"⏰ Время: {escape_html(time)}\n\n"
            "Приносим извинения за неудобства. Вы можете записаться на другое время."
        )
    else:
        text = (
            "❌ <b>Ваша запись отменена</b>\n\n"
            f"📅 Дата: {escape_html(format_date_display(date))}\n"
            f"⏰ Время: {escape_html(time)}\n\n"
            "Вы можете записаться на другое время через главное меню."
        )
    try:
        await bot.send_message(chat_id=user_id, text=text, parse_mode="HTML")
    except TelegramAPIError as e:
        logger.warning("Failed to send cancellation to user %d: %s", user_id, e)


async def notify_admins_cancellation(
    bot: Bot,
    date: str,
    time: str,
    name: str,
    phone: str,
    user_id: int,
    cancelled_by: int,
    username: str | None = None,
) -> None:
    """Notify admins that an appointment was cancelled."""
    user_link = f"@{username}" if username else f'<a href="tg://user?id={user_id}">{user_id}</a>'
    text = (
        "❌ <b>Запись отменена</b>\n\n"
        f"📅 Дата: {escape_html(format_date_display(date))}\n"
        f"⏰ Время: {escape_html(time)}\n"
        f"👤 Имя: {escape_html(name)}\n"
        f"📱 Телефон: {escape_html(phone)}\n"
        f"🆔 {user_link}\n"
        f"🗑 Отменил: <code>{cancelled_by}</code>"
    )
    admins = await db.get_admins()
    for admin in admins:
        try:
            await bot.send_message(chat_id=admin["user_id"], text=text, parse_mode="HTML")
        except TelegramAPIError as e:
            logger.warning("Failed to notify admin %d about cancellation: %s", admin["user_id"], e)


async def notify_user_work_day_closed(
    bot: Bot,
    user_id: int,
    date: str,
    time: str,
) -> None:
    """Notify user that their appointment was cancelled due to work day closure."""
    text = (
        "⚠️ <b>Рабочий день закрыт</b>\n\n"
        f"Ваша запись на {escape_html(format_date_display(date))} в {escape_html(time)} "
        "отменена, так как мастер закрыл этот рабочий день.\n\n"
        "Приносим извинения за неудобства. Вы можете записаться на другой день."
    )
    try:
        await bot.send_message(chat_id=user_id, text=text, parse_mode="HTML")
    except TelegramAPIError as e:
        logger.warning(
            "Failed to notify user %d about work day closure: %s", user_id, e
        )
