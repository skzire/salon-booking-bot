"""Subscription callback handler.

The `sub:check` callback is handled in handlers/booking.py
because it re-enters the booking flow.  This module is kept
for structural clarity and future subscription-related handlers.
"""

from aiogram import Router

router = Router()
