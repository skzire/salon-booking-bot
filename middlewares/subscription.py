"""Subscription check utility.

Not a true aiogram middleware — instead, a helper function called
from handlers that need to verify channel subscription before
allowing booking.
"""

import logging

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError

from config import CHANNEL_ID

logger = logging.getLogger(__name__)

ALLOWED_STATUSES = {
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.CREATOR,  # "creator" in Telegram API
}


async def is_subscribed(bot: Bot, user_id: int) -> bool:
    """Check whether *user_id* is subscribed to the required channel.

    Returns True if subscribed (or if the check cannot be performed
    due to a temporary API error — we prefer to allow the user through
    rather than block them on a transient failure).
    """
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ALLOWED_STATUSES
    except TelegramAPIError as e:
        logger.warning(
            "TelegramAPIError checking subscription for %d: %s — allowing through",
            user_id,
            e,
        )
        return True
    except Exception as e:
        logger.warning(
            "Unexpected error checking subscription for %d: %s — allowing through",
            user_id,
            e,
        )
        return True
