<div align="center">

# Telegram-bot для удобной записи к мастеру

**Полнофункциональный Telegram-бот для автоматизации онлайн-записи к мастеру**

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![aiogram](https://img.shields.io/badge/aiogram-3.x-blue?logo=telegram&logoColor=white)](https://docs.aiogram.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-aiosqlite-green?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

---

## Возможности

| Фича | Описание |
|------|----------|
| 📅 **Запись онлайн** | Пошаговый FSM-процесс: дата → время → имя → телефон → подтверждение |
| 🔒 **Защита от двойной брони** | Атомарное бронирование на уровне SQLite-транзакции |
| 🔔 **Напоминания** | Автоматическое напоминание клиенту за 24 часа до визита |
| 📢 **Уведомления** | Мгновенные уведомления администраторам и в канал при новых записях |
| 👥 **Динамические администраторы** | Добавление/удаление прав через Telegram без перезапуска бота |
| 📋 **Быстрое расписание** | Bulk-создание расписания на месяц по выбранным дням недели |
| ✅ **Проверка подписки** | Обязательная подписка на канал перед записью |
| 🗓️ **Интерактивный календарь** | Визуальные индикаторы занятости: 🟢 свободно 🔴 занято 🟡 нет слотов |
| ❌ **Отмена записей** | Клиентом или администратором с автоуведомлениями |
| 🌍 **Часовые пояса** | Полная поддержка timezone-aware datetime |

---

## Установка

### 1. Клонируйте репозиторий

```bash
git clone https://github.com/your-username/salon-booking-bot.git
cd salon-booking-bot
```

### 2. Создайте виртуальное окружение

```bash
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows
.venv\Scripts\activate
```

### 3. Установите зависимости

```bash
pip install -r requirements.txt
```

### 4. Настройте `.env`

```bash
cp .env.example .env
```

Откройте `.env` и заполните значения:

```env
BOT_TOKEN=ваш_токен_бота
OWNER_ID=ваш_telegram_id
CHANNEL_ID=@имя_канала_или_-100xxxx
CHANNEL_LINK=https://t.me/имя_канала
CHANNEL_POST_ID=@имя_канала_или_-100xxxx
TIMEZONE=Europe/Moscow
```

### 5. Запустите бота

```bash
python bot.py
```

---

## Конфигурация

### Получение BOT_TOKEN
1. Откройте [@BotFather](https://t.me/BotFather) в Telegram
2. Отправьте `/newbot` и следуйте инструкциям
3. Скопируйте токен в `BOT_TOKEN`

### Получение OWNER_ID
- Откройте [@userinfobot](https://t.me/userinfobot) — покажет ваш ID
- Или отправьте `/start` боту [@RawDataBot](https://t.me/RawDataBot)

### Настройка каналов

| Переменная | Описание |
|-----------|----------|
| `CHANNEL_ID` | Канал, подписку на который проверяет бот (`@channel` или `-100xxx`) |
| `CHANNEL_LINK` | Ссылка для кнопки «Подписаться» (`https://t.me/channel`) |
| `CHANNEL_POST_ID` | Канал для публикации уведомлений о новых записях |

> **Важно:** бот должен быть **администратором** в обоих каналах.

---

## Стек технологий

- **[aiogram 3.x](https://docs.aiogram.dev/)** — асинхронный Telegram Bot API фреймворк
- **[aiosqlite](https://aiosqlite.omnilib.dev/)** — асинхронная работа с SQLite
- **[APScheduler](https://apscheduler.readthedocs.io/)** — планировщик напоминаний
- **[python-dotenv](https://github.com/theskumar/python-dotenv)** — загрузка конфигурации из `.env`

---

## Структура проекта

```
salon-booking-bot/
├── bot.py                  # Точка входа, жизненный цикл бота
├── config.py               # Конфигурация и валидация .env
├── database.py             # SQLite + aiosqlite, все CRUD-операции
├── scheduler.py            # APScheduler, напоминания
├── ticket_bot.py           # Дополнительный бот тикетов поддержки
├── requirements.txt        # Зависимости
├── .env.example            # Шаблон переменных окружения
│
├── handlers/               # Обработчики Telegram
│   ├── user.py             # Главное меню, прайс, портфолио, мои записи
│   ├── booking.py          # Процесс записи (FSM)
│   ├── admin.py            # Админ-панель
│   └── subscription.py     # Проверка подписки на канал
│
├── keyboards/              # Inline-клавиатуры
│   ├── user.py             # Клавиатуры пользователя
│   ├── admin.py            # Клавиатуры администратора
│   └── calendar.py         # Интерактивный календарь
│
├── states/                 # FSM-состояния (aiogram)
│   └── booking.py          # BookingState, AdminState
│
├── middlewares/            # Middleware
│   └── subscription.py     # Проверка подписки на канал
│
├── services/               # Бизнес-логика
│   ├── admins.py           # Управление администраторами
│   ├── booking.py          # Логика записи
│   └── notifications.py    # Уведомления
│
└── utils/                  # Вспомогательные утилиты
    ├── dates.py            # Работа с датами и временем
    └── phone.py            # Валидация и нормализация номеров телефона
```

---

## Управление администраторами

Роли:
- **Владелец** (`OWNER_ID`) — полные права, включая управление администраторами. Не может быть удалён.
- **Администратор** — управление расписанием и записями. Не может управлять другими администраторами.

Добавление/удаление администраторов через Telegram (`/admin` → 👥 Администраторы) — **без перезапуска бота**.

---

## Команды бота

| Команда | Описание |
|---------|----------|
| `/start` | Главное меню |
| `/admin` | Открыть панель администратора |

---

## 📄 Лицензия

Распространяется под лицензией [MIT](LICENSE).
