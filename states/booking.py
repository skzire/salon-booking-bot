"""FSM states for the booking process, admin operations, and settings editing."""

from aiogram.fsm.state import State, StatesGroup


class BookingState(StatesGroup):
    choosing_date = State()
    choosing_time = State()
    entering_name = State()
    entering_phone = State()
    confirmation = State()


class AdminState(StatesGroup):
    adding_admin = State()
    adding_slots_times = State()


class SettingsState(StatesGroup):
    editing_prices = State()
    editing_portfolio = State()


class BulkScheduleState(StatesGroup):
    choosing_weekdays = State()
    entering_slots = State()
    confirming = State()
