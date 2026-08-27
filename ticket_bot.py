"""
Telegram Ticket Bot — система тикетов на базе тем (Topics/Forum).

Стек: Python 3.10+, aiogram 3.x, aiosqlite
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import aiosqlite
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command, Filter
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.exceptions import TelegramBadRequest
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Константы
# ---------------------------------------------------------------------------
BOT_TOKEN: str = os.getenv("TICKET_BOT_TOKEN", "")
if not BOT_TOKEN:
    raise ValueError("TICKET_BOT_TOKEN is required in .env")

_group_id = os.getenv("TICKET_SUPPORT_GROUP_ID", "")
if not _group_id:
    raise ValueError("TICKET_SUPPORT_GROUP_ID is required in .env")
SUPPORT_GROUP_ID: int = int(_group_id)

DB_PATH: str = os.getenv("TICKET_DB_PATH", "tickets.db")

# ID операторов для пинга при новом тикете (через запятую в .env)
_operator_ids_str: str = os.getenv("TICKET_OPERATOR_IDS", "")
OPERATOR_IDS: list[int] = (
    [int(x.strip()) for x in _operator_ids_str.split(",") if x.strip()]
    if _operator_ids_str
    else []
)

# Логирование
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Инициализация бота, диспетчера и роутера
# ---------------------------------------------------------------------------
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# ---------------------------------------------------------------------------
# База данных — вспомогательные функции
# ---------------------------------------------------------------------------


async def init_db() -> None:
    """Создаёт три таблицы: tickets, blacklist, templates."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                thread_id   INTEGER NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'open',
                created_at  TEXT    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS blacklist (
                user_id INTEGER PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS templates (
                name TEXT PRIMARY KEY COLLATE NOCASE,
                text TEXT NOT NULL
            );
            """
        )
        await db.commit()
    logger.info("База данных инициализирована.")


# ——— Тикеты ———


async def create_ticket(user_id: int, thread_id: int) -> int:
    """Создаёт новую запись тикета и возвращает её id."""
    now = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "INSERT INTO tickets (user_id, thread_id, status, created_at) VALUES (?, ?, 'open', ?)",
            (user_id, thread_id, now),
        )
        await db.commit()
        return cursor.lastrowid


async def get_active_ticket(user_id: int) -> dict | None:
    """Возвращает активный тикет для пользователя или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM tickets WHERE user_id = ? AND status = 'open' "
            "ORDER BY id DESC LIMIT 1",
            (user_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


async def get_user_by_thread(thread_id: int) -> dict | None:
    """Возвращает тикет по thread_id, если статус 'open'."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM tickets WHERE thread_id = ? AND status = 'open' LIMIT 1",
            (thread_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


async def close_ticket(thread_id: int) -> None:
    """Помечает тикет как закрытый."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE tickets SET status = 'closed' "
            "WHERE thread_id = ? AND status = 'open'",
            (thread_id,),
        )
        await db.commit()


async def get_next_ticket_id() -> int:
    """Возвращает предполагаемый ID следующего тикета."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT MAX(id) AS max_id FROM tickets")
        row = await cursor.fetchone()
        return (row[0] or 0) + 1


# ——— Автоочистка ———

TICKET_LIFETIME_HOURS = 48


async def get_expired_tickets() -> list[dict]:
    """Возвращает открытые тикеты старше TICKET_LIFETIME_HOURS часов."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=TICKET_LIFETIME_HOURS)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM tickets WHERE status = 'open' AND created_at < ?",
            (cutoff,),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def _delete_ticket_topic(thread_id: int) -> None:
    """Архивирует и удаляет тему, закрывает тикет в БД."""
    try:
        await bot.close_forum_topic(chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id)
    except TelegramBadRequest:
        pass
    try:
        await bot.delete_forum_topic(chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id)
    except TelegramBadRequest:
        pass
    await close_ticket(thread_id)


async def auto_cleanup_loop() -> None:
    """Фоновая задача: каждые 30 минут удаляет тикеты старше 48ч."""
    while True:
        await asyncio.sleep(30 * 60)
        try:
            expired = await get_expired_tickets()
            if not expired:
                continue
            for ticket in expired:
                logger.info(
                    "Автоудаление тикета #%d (thread_id=%d) — старше %dч",
                    ticket["id"], ticket["thread_id"], TICKET_LIFETIME_HOURS,
                )
                await _delete_ticket_topic(ticket["thread_id"])
        except Exception as e:
            logger.error("Ошибка автоочистки: %s", e)


# ——— Чёрный список ———


async def is_banned(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT 1 FROM blacklist WHERE user_id = ?", (user_id,)
        )
        return await cursor.fetchone() is not None


async def ban_user(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO blacklist (user_id) VALUES (?)", (user_id,)
        )
        await db.commit()


async def unban_user(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM blacklist WHERE user_id = ?", (user_id,))
        await db.commit()


# ——— Шаблоны ответов ———


async def add_template(name: str, text: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO templates (name, text) VALUES (?, ?)",
            (name, text),
        )
        await db.commit()


async def del_template(name: str) -> bool:
    """Удаляет шаблон. Возвращает True, если шаблон был удалён."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "DELETE FROM templates WHERE name = ? COLLATE NOCASE", (name,)
        )
        await db.commit()
        return cursor.rowcount > 0


async def get_template(name: str) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT text FROM templates WHERE name = ? COLLATE NOCASE", (name,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None


async def list_templates() -> list[tuple[str, str]]:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT name, text FROM templates ORDER BY name")
        return await cursor.fetchall()


# ——— Статистика ———


async def get_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM tickets WHERE status = 'open'")
        open_count = (await cur.fetchone())[0]

        cur = await db.execute("SELECT COUNT(*) FROM tickets")
        total_count = (await cur.fetchone())[0]

        cur = await db.execute("SELECT COUNT(*) FROM blacklist")
        banned_count = (await cur.fetchone())[0]

    return {"open": open_count, "total": total_count, "banned": banned_count}


# ---------------------------------------------------------------------------
# Фильтр: игнорировать сообщения от самого бота
# ---------------------------------------------------------------------------


class NotSelf(Filter):
    """Пропускает только сообщения, отправленные не самим ботом."""

    async def __call__(self, message: Message, bot: Bot) -> bool:
        return message.from_user is not None and message.from_user.id != bot.id


not_self = NotSelf()

# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------


def _build_user_card(message: Message, ticket_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """Формирует карточку клиента + кнопку закрытия."""
    user = message.from_user
    name = user.first_name or ""
    if user.last_name:
        name += f" {user.last_name}"
    username = f"@{user.username}" if user.username else "нет"
    link = (
        f'<a href="tg://user?id={user.id}">{name}</a>'
        if name
        else f'<a href="tg://user?id={user.id}">user#{user.id}</a>'
    )
    text = (
        f"🎟 Тикет #{ticket_id}\n"
        f"👤 {link}\n"
        f"📝 Юзернейм: {username}\n"
        f"🔑 ID: <code>{user.id}</code>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔒 Закрыть тикет", callback_data="close_ticket")]
    ])
    return text, kb


async def _build_mentions() -> str:
    """Строит строку пингов операторов."""
    if not OPERATOR_IDS:
        return ""
    mentions = []
    for op_id in OPERATOR_IDS:
        try:
            member = await bot.get_chat_member(SUPPORT_GROUP_ID, op_id)
            u = member.user
            if u.username:
                mentions.append(f"@{u.username}")
            else:
                n = u.first_name or f"user#{op_id}"
                mentions.append(f'<a href="tg://user?id={op_id}">{n}</a>')
        except Exception:
            pass
    return " ".join(mentions)


# ---------------------------------------------------------------------------
# Хэндлер: Кнопка «Закрыть тикет» (callback)
# ---------------------------------------------------------------------------


@router.callback_query(F.data == "close_ticket", F.message.message_thread_id)
async def handle_close_btn(callback: CallbackQuery) -> None:
    """Закрывает тикет по кнопке в карточке."""
    thread_id = callback.message.message_thread_id
    ticket = await get_user_by_thread(thread_id)

    if ticket is None:
        await callback.answer("Тикет уже закрыт.", show_alert=True)
        return

    user_id = ticket["user_id"]
    closer = callback.from_user.first_name or callback.from_user.username or "Оператор"

    # Прощальное клиенту
    try:
        await bot.send_message(
            chat_id=user_id,
            text="Если вам снова понадобится помощь, "
            "просто напишите нам. Спасибо за обращение!",
        )
    except TelegramBadRequest:
        pass

    # Обновляем карточку на «закрыто»
    try:
        await bot.edit_message_text(
            chat_id=SUPPORT_GROUP_ID,
            message_id=callback.message.message_id,
            text=f"🔒 <b>Тикет #{ticket['id']} закрыт</b>\n"
                 f"Оператор: {closer}",
            parse_mode="HTML",
        )
    except TelegramBadRequest:
        pass

    # Уведомление в теме (видят только админы)
    try:
        await bot.send_message(
            chat_id=SUPPORT_GROUP_ID,
            message_thread_id=thread_id,
            text=f"🔒 Тикет закрыт оператором {closer}.",
        )
    except TelegramBadRequest:
        pass

    # Удаляем тему (close → delete)
    try:
        await bot.close_forum_topic(
            chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id
        )
    except TelegramBadRequest as e:
        logger.warning("Не удалось архивировать тему: %s", e)
    try:
        await bot.delete_forum_topic(
            chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id
        )
    except TelegramBadRequest as e:
        logger.warning("Не удалось удалить тему: %s", e)

    await close_ticket(thread_id)
    await callback.answer("Тикет закрыт ✅")


# ---------------------------------------------------------------------------
# Хэндлер: /close (резервная команда, только в теме)
# ---------------------------------------------------------------------------


@router.message(
    Command("close"),
    F.chat.id == SUPPORT_GROUP_ID,
    F.message_thread_id,
    not_self,
)
async def handle_close(message: Message) -> None:
    thread_id = message.message_thread_id
    ticket = await get_user_by_thread(thread_id)
    if ticket is None:
        return

    user_id = ticket["user_id"]
    closer = message.from_user.first_name or message.from_user.username or "Оператор"

    try:
        await bot.send_message(
            chat_id=user_id,
            text="Если вам снова понадобится помощь, "
            "просто напишите нам. Всего доброго! Диалог завершен.",
        )
    except TelegramBadRequest:
        pass

    try:
        await bot.send_message(
            chat_id=SUPPORT_GROUP_ID,
            message_thread_id=thread_id,
            text=f"🔒 Тикет закрыт оператором {closer}.",
        )
    except TelegramBadRequest:
        pass

    try:
        await bot.close_forum_topic(
            chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id
        )
    except TelegramBadRequest as e:
        logger.warning("Не удалось архивировать тему: %s", e)
    try:
        await bot.delete_forum_topic(
            chat_id=SUPPORT_GROUP_ID, message_thread_id=thread_id
        )
    except TelegramBadRequest as e:
        logger.warning("Не удалось удалить тему: %s", e)

    await close_ticket(thread_id)


# ---------------------------------------------------------------------------
# Хэндлер: /tpl — управление шаблонами
# ---------------------------------------------------------------------------


@router.message(Command("tpl"), F.chat.id == SUPPORT_GROUP_ID, not_self)
async def handle_tpl(message: Message) -> None:
    """
    /tpl             — список шаблонов
    /tpl add <имя> <текст> — создать/перезаписать
    /tpl del <имя>       — удалить
    """
    parts = (message.text or "").split(maxsplit=2)

    # Список шаблонов
    if len(parts) < 2 or parts[1].lower() not in ("add", "del"):
        templates = await list_templates()
        if not templates:
            await message.answer(
                "📋 Шаблоны не созданы.\n\n"
                "/tpl add <имя> <текст>\n"
                "/tpl del <имя>"
            )
            return
        lines = ["📋 <b>Шаблоны:</b>\n"]
        for name, tpl_text in templates:
            preview = (tpl_text[:50] + "...") if len(tpl_text) > 50 else tpl_text
            lines.append(f"• <code>!{name}</code> — {preview}")
        await message.answer("\n".join(lines), parse_mode="HTML")
        return

    action = parts[1].lower()

    if action == "add":
        if len(parts) < 3:
            await message.answer("⚠️ Формат: /tpl add <имя> <текст>")
            return
        name_and_text = parts[2].split(maxsplit=1)
        if len(name_and_text) < 2:
            await message.answer("⚠️ Формат: /tpl add <имя> <текст>")
            return
        await add_template(name_and_text[0], name_and_text[1])
        await message.answer(
            f"✅ Шаблон <code>!{name_and_text[0]}</code> создан.",
            parse_mode="HTML",
        )

    elif action == "del":
        if len(parts) < 3:
            await message.answer("⚠️ Формат: /tpl del <имя>")
            return
        name = parts[2]
        if await del_template(name):
            await message.answer(
                f"✅ Шаблон <code>!{name}</code> удалён.",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                f"⚠️ Шаблон <code>!{name}</code> не найден.",
                parse_mode="HTML",
            )


# ---------------------------------------------------------------------------
# Хэндлер: /ban — блокировка пользователя (внутри темы)
# ---------------------------------------------------------------------------


@router.message(
    Command("ban"),
    F.chat.id == SUPPORT_GROUP_ID,
    F.message_thread_id,
    not_self,
)
async def handle_ban(message: Message) -> None:
    ticket = await get_user_by_thread(message.message_thread_id)
    if ticket is None:
        await message.answer("⚠️ Активный тикет не найден.")
        return

    user_id = ticket["user_id"]
    await ban_user(user_id)

    # Уведомляем клиента
    try:
        await bot.send_message(
            chat_id=user_id,
            text="Вы заблокированы в системе поддержки.",
        )
    except TelegramBadRequest:
        pass

    # Уведомление в теме
    try:
        await bot.send_message(
            chat_id=SUPPORT_GROUP_ID,
            message_thread_id=message.message_thread_id,
            text=f"🚫 Пользователь ID <code>{user_id}</code> заблокирован.",
            parse_mode="HTML",
        )
    except TelegramBadRequest:
        pass

    # Архивируем + удаляем тему
    try:
        await bot.close_forum_topic(
            chat_id=SUPPORT_GROUP_ID,
            message_thread_id=message.message_thread_id,
        )
    except TelegramBadRequest:
        pass
    try:
        await bot.delete_forum_topic(
            chat_id=SUPPORT_GROUP_ID,
            message_thread_id=message.message_thread_id,
        )
    except TelegramBadRequest:
        pass

    await close_ticket(message.message_thread_id)
    await message.answer(f"✅ Пользователь ID {user_id} заблокирован, тикет закрыт.")


# ---------------------------------------------------------------------------
# Хэндлер: /unban — разблокировка (любое место в группе)
# ---------------------------------------------------------------------------


@router.message(Command("unban"), F.chat.id == SUPPORT_GROUP_ID, not_self)
async def handle_unban(message: Message) -> None:
    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.answer("⚠️ Формат: /unban <user_id>")
        return

    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("⚠️ Некорректный ID.")
        return

    await unban_user(user_id)
    await message.answer(f"✅ Пользователь ID {user_id} разблокирован.")


# ---------------------------------------------------------------------------
# Хэндлер: /stats — статистика
# ---------------------------------------------------------------------------


@router.message(Command("stats"), F.chat.id == SUPPORT_GROUP_ID, not_self)
async def handle_stats(message: Message) -> None:
    s = await get_stats()
    await message.answer(
        f"📊 <b>Статистика:</b>\n\n"
        f"🔴 Открытых тикетов: {s['open']}\n"
        f"📋 Всего тикетов: {s['total']}\n"
        f"🚫 Заблокировано: {s['banned']}",
        parse_mode="HTML",
    )


# ---------------------------------------------------------------------------
# Хэндлер: Ответы оператора + шаблоны (внутри тем)
# ---------------------------------------------------------------------------


@router.message(F.chat.id == SUPPORT_GROUP_ID, F.message_thread_id, not_self)
async def handle_support_reply(message: Message) -> None:
    """
    Пересылает ответ оператора клиенту.
    Если сообщение начинается с ! — разворачивает шаблон.
    """
    thread_id = message.message_thread_id
    ticket = await get_user_by_thread(thread_id)
    if ticket is None:
        return

    user_id = ticket["user_id"]

    # —— Проверка шаблона: !имя ——
    if message.text and message.text.startswith("!"):
        tpl_name = message.text[1:].strip().split()[0] if message.text[1:].strip() else ""
        if tpl_name:
            tpl_text = await get_template(tpl_name)
            if tpl_text:
                # Удаляем сообщение оператора с !имя
                try:
                    await message.delete()
                except TelegramBadRequest:
                    pass
                # Отправляем развёрнутый шаблон в тему
                try:
                    await bot.send_message(
                        chat_id=SUPPORT_GROUP_ID,
                        message_thread_id=thread_id,
                        text=tpl_text,
                    )
                except TelegramBadRequest:
                    pass
                # Копируем клиенту
                try:
                    await bot.send_message(chat_id=user_id, text=tpl_text)
                except TelegramBadRequest:
                    pass
                return

    # —— Обычная пересылка ——
    try:
        await bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
    except TelegramBadRequest:
        logger.info("Пользователь user_id=%d заблокировал бота.", user_id)


# ---------------------------------------------------------------------------
# Хэндлер: Сообщения от клиентов в ЛС бота
# ---------------------------------------------------------------------------


@router.message(F.chat.type == "private", not_self)
async def handle_private_message(message: Message) -> None:
    """
    Перехватывает любое сообщение от клиента.
    Проверяет бан, создаёт тему при необходимости,
    пингует операторов.
    """
    user_id = message.from_user.id

    # Проверка бана
    if await is_banned(user_id):
        return

    ticket = await get_active_ticket(user_id)

    if ticket is None:
        # ---------- Создаём новую тему ----------
        display_name = (
            message.from_user.username
            or message.from_user.first_name
            or str(user_id)
        )

        next_id = await get_next_ticket_id()
        topic_name = f"Тикет #{next_id} | {display_name}"

        try:
            topic = await bot.create_forum_topic(
                chat_id=SUPPORT_GROUP_ID,
                name=topic_name,
            )
        except TelegramBadRequest as e:
            logger.error("Не удалось создать тему: %s", e)
            await message.answer(
                "К сожалению, не удалось создать тикет. "
                "Попробуйте позже."
            )
            return

        thread_id = topic.message_thread_id

        # Сохраняем тикет в БД
        ticket_id = await create_ticket(user_id=user_id, thread_id=thread_id)
        logger.info("Создан тикет #%d для user_id=%d", ticket_id, user_id)

        # Карточка клиента в теме
        text, kb = _build_user_card(message, ticket_id)
        try:
            await bot.send_message(
                chat_id=SUPPORT_GROUP_ID,
                message_thread_id=thread_id,
                text=text,
                parse_mode="HTML",
                reply_markup=kb,
            )
        except TelegramBadRequest as e:
            logger.warning("Не удалось отправить карточку: %s", e)

        # Пинг операторов
        mentions = await _build_mentions()
        if mentions:
            try:
                await bot.send_message(
                    chat_id=SUPPORT_GROUP_ID,
                    message_thread_id=thread_id,
                    text=f"🔔 <b>Новый тикет!</b>\n{mentions}",
                    parse_mode="HTML",
                )
            except TelegramBadRequest:
                pass

        # Авто-ответ клиенту
        await message.answer(
            "Спасибо за обращение! Пожалуйста, опишите вашу проблему "
            "как можно подробнее — это поможет быстрее её решить. "
            "К вам подключится первый свободный оператор."
        )
    else:
        thread_id = ticket["thread_id"]

    # ---------- Пересылаем сообщение в тему ----------
    try:
        await bot.copy_message(
            chat_id=SUPPORT_GROUP_ID,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
            message_thread_id=thread_id,
        )
    except TelegramBadRequest as e:
        logger.warning("Не удалось переслать сообщение: %s", e)


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------


async def main() -> None:
    await init_db()
    logger.info("Бот запущен.")
    await bot.delete_webhook(drop_pending_updates=True)
    # Запускаем фоновую автоочистку
    asyncio.create_task(auto_cleanup_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
