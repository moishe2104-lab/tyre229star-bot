```python
    return "\n".join(lines)


# ================== КОМАНДЫ ==================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    try:
        save_user(user.id, chat.id)
    except Exception:
        logging.exception("Не удалось сохранить пользователя")

    context.user_data.clear()

    await update.message.reply_text(
        "⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Здесь ты можешь купить Telegram Stars, подарки "
        "и Telegram Premium.",
        reply_markup=main_menu(),
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("Нет доступа.")
        return

    context.user_data["broadcast_mode"] = True
    await update.message.reply_text(
        "Отправь текст для рассылки всем пользователям бота.\n"
        "Для отмены используй /cancelbroadcast."
    )


async def cancel_broadcast(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("Нет доступа.")
        return

    context.user_data.pop("broadcast_mode", None)
    await update.message.reply_text("Рассылка отменена.")


async def stop_broadcasts(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("Нет доступа.")
        return

    context.user_data.pop("broadcast_mode", None)
    await update.message.reply_text("Режим рассылки остановлен.")


# ================== ОБРАБОТКА КНОПОК ==================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "back":
        context.user_data.clear()
        await query.message.reply_text(
            "Главное меню:",
            reply_markup=main_menu(),
        )

    elif data == "about":
        await query.message.reply_text(
            "ℹ️ <b>ЧТО УМЕЕТ ЭТОТ БОТ?</b>\n\n"
            "⭐ Покупка Telegram Stars\n"
            "🎁 Покупка Telegram-подарков\n"
            "💎 Покупка Telegram Premium на 3, 6 и 12 месяцев\n"
            "💰 Просмотр актуального прайса\n"
            "🏦 Просмотр реквизитов для оплаты\n"
            "📩 Уведомления о статусе заказа\n"
            "🆘 Связь с поддержкой @TYRE229\n"
            "⭐ Просмотр отзывов покупателей",
            parse_mode="HTML",
        )

    elif data == "buy":
        await query.message.reply_text(
            "⭐ Выбери количество звёзд:",
            reply_markup=stars_keyboard(),
        )

    elif data == "gifts":
        await query.message.reply_text(
            "🎁 Выбери подарок:",
            reply_markup=gifts_keyboard(),
        )

    elif data == "premium":
        await query.message.reply_text(
            "💎 Выбери срок Telegram Premium:",
            reply_markup=premium_keyboard(),
        )

    elif data == "price":
        price_text = "💰 <b>ПРАЙС TYRE229 STARS</b>\n\n"
        price_text += "<b>⭐ Telegram Stars:</b>\n"

        for number, price in PRICES.items():
            price_text += f"{number} ⭐ — {price} грн\n"

        price_text += (
            "\n<b>🎁 Подарки:</b>\n"
            "🎁 Мишка — 13 ⭐ — 12 грн\n"
            "🌹 Роза — 21 ⭐ — 21 грн\n"
            "🚀 Ракета — 43 ⭐ — 39 грн\n"
            "🎄 Рождественский мишка — 43 ⭐ — 40 грн\n"
            "\n<b>💎 Telegram Premium:</b>\n"
            "3 месяца — 540 грн\n"
            "6 месяцев — 720 грн\n"
            "12 месяцев — 1300 грн"
        )

        await query.message.reply_text(
            price_text,
            parse_mode="HTML",
        )

    elif data == "payment":
        await query.message.reply_text(
            payment_text(),
            parse_mode="HTML",
        )

    elif data.startswith("stars_"):
        stars = int(data.split("_")[1])
        price = PRICES[stars]

        context.user_data.update({
            "step": "username",
            "product_type": "stars",
            "stars": stars,
            "price": price,
            "product_name": f"{stars} ⭐",
            "product_details": f"{stars} Telegram Stars",
        })

        await query.message.reply_text(
            f"Ты выбрал {stars} ⭐ за {price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data == "custom_stars":
        context.user_data.clear()
        context.user_data["step"] = "custom_stars"

        await query.message.reply_text(
            "✍️ Введи нужное количество звёзд.\n"
            "Минимум — 50, максимум — 100000."
        )

    elif data.startswith("gift_"):
        index = int(data.split("_")[1])

        if index < 0 or index >= len(GIFTS):
            await query.message.reply_text("Подарок не найден.")
            return

        name, stars, price = GIFTS[index]

        context.user_data.update({
            "step": "username",
            "product_type": "gift",
            "stars": stars,
            "price": price,
            "product_name": name,
            "product_details": f"{name} — {stars} ⭐",
        })

        await query.message.reply_text(
            f"Ты выбрал {name} за {price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data.startswith("premium_"):
        months = int(data.split("_")[1])

        if months not in PREMIUM:
            await query.message.reply_text("Такой срок Premium не найден.")
            return

        price = PREMIUM[months]
        duration = "1 год" if months == 12 else f"{months} месяцев"

        context.user_data.update({
            "step": "username",
            "product_type": "premium",
            "stars": 0,
            "price": price,
            "product_name": f"Telegram Premium — {duration}",
            "product_details": f"Telegram Premium на {duration}",
        })

        await query.message.reply_text(
            f"Ты выбрал Telegram Premium на {duration} за {price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data == "confirm":
        if context.user_data.get("step") != "confirm":
            await query.message.reply_text(
                "Нет заказа для подтверждения. Начни оформление заново."
            )
            return

        user = update.effective_user
        chat = update.effective_chat
        username = context.user_data["buyer_username"]

        try:
            order_id, amount_kop = create_order(
                user_id=user.id,
                chat_id=chat.id,
                username=username,
                stars=context.user_data.get("stars", 0),
                price=context.user_data["price"],
                product_type=context.user_data["product_type"],
                product_name=context.user_data["product_name"],
                product_details=context.user_data["product_details"],
            )
        except Exception:
            logging.exception("Не удалось создать заказ")

            await query.message.reply_text(
                "❌ Не удалось создать заказ. Попробуй позже."
            )
            return

        amount = format_amount(amount_kop)

        await query.message.reply_text(
            f"✅ <b>ЗАКАЗ №{order_id} СОЗДАН!</b>\n\n"
            f"Товар: {escape(context.user_data['product_name'])}\n"
            f"Получатель: {escape(username)}\n\n"
            f"💰 <b>К оплате: {amount} грн</b>\n\n"
            "🚨 <b>ОБЯЗАТЕЛЬНО ПЕРЕВЕДИ ТОЧНУЮ СУММУ С КОПЕЙКАМИ!</b>\n"
            "❗ <b>Если изменить копейки, платёж может быть не идентифицирован!</b>\n\n"
            f"{payment_text(amount_kop)}",
            parse_mode="HTML",
        )

        admin_text = (
            f"🆕 <b>НОВЫЙ ЗАКАЗ №{order_id}</b>\n\n"
            f"Товар: {escape(context.user_data['product_name'])}\n"
            f"Детали: {escape(context.user_data.get('product_details', ''))}\n"
            f"Получатель: {escape(username)}\n"
            f"Цена: {amount} грн\n"
            f"Покупатель ID: <code>{user.id}</code>"
        )

        admin_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Заказ выполнен",
                    callback_data=f"done_{order_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ Заказ не выполнен",
                    callback_data=f"failed_{order_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "🚫 Заказ отменён",
                    callback_data=f"cancel_reason_{order_id}",
                )
            ],
        ])

        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=admin_text,
                    parse_mode="HTML",
                    reply_markup=admin_keyboard,
                )
            except Exception:
                logging.exception(
                    "Не удалось отправить заказ администратору %s",
                    admin_id,
                )

        context.user_data.clear()

    elif data.startswith("done_"):
        if query.from_user.id not in ADMIN_IDS:
            await query.message.reply_text("Нет доступа.")
            return

        order_id = int(data.split("_")[1])

        try:
            result = start_order_completion(order_id)
        except Exception:
            logging.exception("Ошибка изменения статуса заказа")
            await query.message.reply_text("Ошибка базы данных.")
            return

        if not result:
            await query.message.reply_text(
                "Заказ уже обработан, отменён или не найден."
            )
            return

        buyer_chat_id = result[1]

        set_order_status(order_id, "completed")

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    f"✅ Ваш заказ №{order_id} выполнен!\n\n"
                    "Спасибо за покупку в TYRE229 STARS."
                ),
            )
        except Exception:
            logging.exception("Не удалось уведомить покупателя")

        await query.message.edit_text(
            f"✅ ЗАКАЗ №{order_id} ВЫПОЛНЕН",
            reply_markup=None,
        )

    elif data.startswith("failed_"):
        if query.from_user.id not in ADMIN_IDS:
            await query.message.reply_text("Нет доступа.")
            return

        order_id = int(data.split("_")[1])

        try:
            result = start_order_completion(order_id)
        except Exception:
            logging.exception("Ошибка изменения статуса заказа")
            await query.message.reply_text("Ошибка базы данных.")
            return

        if not result:
            await query.message.reply_text(
                "Заказ уже обработан, отменён или не найден."
            )
            return

        buyer_chat_id = result[1]

        set_order_status(order_id, "failed")

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    f"❌ Ваш заказ №{order_id} не выполнен.\n\n"
                    "Возможно, оплата не поступила. "
                    "Если вы оплатили заказ, обратитесь в поддержку @TYRE229."
                ),
            )
        except Exception:
            logging.exception("Не удалось уведомить покупателя")

        await query.message.edit_text(
            f"❌ ЗАКАЗ №{order_id} НЕ ВЫПОЛНЕН",
            reply_markup=None,
        )

    elif data.startswith("cancel_reason_"):
        if query.from_user.id not in ADMIN_IDS:
            await query.message.reply_text("Нет доступа.")
            return

        order_id = int(data.split("_")[2])

        context.user_data["admin_cancel_order_id"] = order_id
        context.user_data["admin_order_message_id"] = query.message.message_id
        context.user_data["admin_order_chat_id"] = query.message.chat_id

        await query.message.reply_text(
            f"Напиши причину отмены заказа №{order_id}."
        )

    elif data == "payment":
        await query.message.reply_text(
            payment_text(),
            parse_mode="HTML",
        )import os
import re
import asyncio
import logging
import secrets
from html import escape

import psycopg
from dotenv import load_dotenv

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import Forbidden, RetryAfter
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

load_dotenv()

# ================== НАСТРОЙКИ ==================

TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
MONOBANK_CARD = os.getenv("MONOBANK_CARD", "").strip()
PRIVATBANK_CARD = os.getenv("PRIVATBANK_CARD", "").strip()


def load_admin_ids():
    raw_ids = os.getenv("ADMIN_IDS", "").strip()

    if raw_ids:
        return {
            int(value.strip())
            for value in raw_ids.split(",")
            if value.strip()
        }

    legacy_id = os.getenv("ADMIN_CHAT_ID", "0").strip()
    return {int(legacy_id)} if legacy_id and legacy_id != "0" else set()


ADMIN_IDS = load_admin_ids()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

# ================== ПРАЙС ЗВЁЗД ==================

PRICES = {
    50: 42,
    75: 62,
    100: 80,
    150: 120,
    200: 160,
    250: 200,
    300: 235,
    400: 310,
    500: 405,
    750: 595,
    1000: 805,
}

CUSTOM_PRICE_PER_STAR = 0.80

# ================== ПОДАРКИ ==================

GIFTS = [
    ("🎁 Мишка", 13, 12),
    ("🌹 Роза", 21, 21),
    ("🚀 Ракета", 43, 39),
    ("🎄 Рождественский мишка", 43, 40),
]

# ================== TELEGRAM PREMIUM ==================

PREMIUM = {
    3: 540,
    6: 720,
    12: 1300,
}


# ================== БАЗА ДАННЫХ ==================

def db_connect():
    return psycopg.connect(DATABASE_URL, connect_timeout=15)


def init_db():
    with db_connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                active BOOLEAN NOT NULL DEFAULT TRUE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                chat_id BIGINT NOT NULL,
                stars INTEGER NOT NULL DEFAULT 0,
                base_price INTEGER NOT NULL,
                amount_kop INTEGER NOT NULL,
                username TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                product_type TEXT NOT NULL DEFAULT 'stars',
                product_name TEXT NOT NULL DEFAULT '',
                product_details TEXT NOT NULL DEFAULT ''
            )
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS stars INTEGER NOT NULL DEFAULT 0
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS base_price INTEGER NOT NULL DEFAULT 0
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS amount_kop INTEGER NOT NULL DEFAULT 0
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS username TEXT NOT NULL DEFAULT ''
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending'
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS product_type TEXT NOT NULL DEFAULT 'stars'
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS product_name TEXT NOT NULL DEFAULT ''
        """)

        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS product_details TEXT NOT NULL DEFAULT ''
        """)

        conn.execute("""
            UPDATE orders
            SET status = 'pending'
            WHERE status = 'processing'
        """)

    logging.info("База данных готова")


def save_user(user_id, chat_id):
    with db_connect() as conn:
        conn.execute("""
            INSERT INTO users (user_id, chat_id, active)
            VALUES (%s, %s, TRUE)
            ON CONFLICT (user_id)
            DO UPDATE SET
                chat_id = EXCLUDED.chat_id,
                active = TRUE
        """, (user_id, chat_id))


def unsubscribe_user(user_id):
    with db_connect() as conn:
        conn.execute("""
            UPDATE users
            SET active = FALSE
            WHERE user_id = %s
        """, (user_id,))


def get_active_users():
    with db_connect() as conn:
        return conn.execute("""
            SELECT user_id, chat_id
            FROM users
            WHERE active = TRUE
        """).fetchall()


def create_order(
    user_id,
    chat_id,
    username,
    stars,
    price,
    product_type,
    product_name,
    product_details,
):
    with db_connect() as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (2292026,),
        )

        rows = conn.execute("""
            SELECT MOD(amount_kop, 100)
            FROM orders
            WHERE base_price = %s
              AND status IN ('pending', 'processing')
        """, (price,)).fetchall()

        used_kopecks = {int(row[0]) for row in rows}
        available = [
            number
            for number in range(1, 100)
            if number not in used_kopecks
        ]

        if not available:
            raise RuntimeError(
                "Все варианты копеек для этой цены заняты. Попробуй позже."
            )

        amount_kop = price * 100 + secrets.choice(available)

        row = conn.execute("""
            INSERT INTO orders (
                user_id, chat_id, stars, base_price,
                amount_kop, username, status,
                product_type, product_name, product_details
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                'pending', %s, %s, %s
            )
            RETURNING id
        """, (
            user_id,
            chat_id,
            stars,
            price,
            amount_kop,
            username,
            product_type,
            product_name,
            product_details,
        )).fetchone()

        return int(row[0]), amount_kop


def start_order_completion(order_id):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE orders
            SET status = 'processing'
            WHERE id = %s AND status = 'pending'
            RETURNING id, chat_id, product_name
        """, (order_id,)).fetchone()


def set_order_status(order_id, status):
    with db_connect() as conn:
        conn.execute("""
            UPDATE orders
            SET status = %s
            WHERE id = %s
        """, (status, order_id))


def cancel_order_db(order_id):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE orders
            SET status = 'cancelled'
            WHERE id = %s
              AND status IN ('pending', 'processing')
            RETURNING chat_id
        """, (order_id,)).fetchone()


# ================== КЛАВИАТУРЫ ==================

def main_menu():
    keyboard = [
        [InlineKeyboardButton("⭐ Купить звёзды", callback_data="buy")],
        [InlineKeyboardButton("🎁 Купить подарки", callback_data="gifts")],
        [InlineKeyboardButton("💎 Купить Telegram Premium", callback_data="premium")],
        [InlineKeyboardButton("💰 Прайс", callback_data="price")],
        [InlineKeyboardButton("ℹ️ Что умеет этот бот", callback_data="about")],
        [InlineKeyboardButton("💳 Реквизиты банков", callback_data="payment")],
        [InlineKeyboardButton("💬 Поддержка", url="https://t.me/TYRE229")],
        [InlineKeyboardButton("⭐ Отзывы", url="https://t.me/OTZYVYTYRE229")],
    ]
    return InlineKeyboardMarkup(keyboard)


def stars_keyboard():
    values = list(PRICES.keys())
    keyboard = []

    for i in range(0, len(values), 2):
        keyboard.append([
            InlineKeyboardButton(
                f"{number} ⭐ — {PRICES[number]} грн",
                callback_data=f"stars_{number}",
            )
            for number in values[i:i + 2]
        ])

    keyboard.append([
        InlineKeyboardButton(
            "✍️ Указать своё количество",
            callback_data="custom_stars",
        )
    ])

    keyboard.append([
        InlineKeyboardButton("⬅️ Назад", callback_data="back")
    ])

    return InlineKeyboardMarkup(keyboard)


def gifts_keyboard():
    keyboard = []

    for index, (name, stars, price) in enumerate(GIFTS):
        keyboard.append([
            InlineKeyboardButton(
                f"{name} — {stars} ⭐ — {price} грн",
                callback_data=f"gift_{index}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton("⬅️ Назад", callback_data="back")
    ])

    return InlineKeyboardMarkup(keyboard)


def premium_keyboard():
    keyboard = []

    for months, price in PREMIUM.items():
        if months == 12:
            label = f"💎 1 год — {price} грн"
        else:
            label = f"💎 {months} месяцев — {price} грн"

        keyboard.append([
            InlineKeyboardButton(
                label,
                callback_data=f"premium_{months}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton("⬅️ Назад", callback_data="back")
    ])

    return InlineKeyboardMarkup(keyboard)


# ================== ОПЛАТА ==================

def format_amount(amount_kop):
    return f"{amount_kop // 100}.{amount_kop % 100:02d}"


def payment_text(amount_kop=None):
    mono = (
        escape(MONOBANK_CARD)
        if MONOBANK_CARD
        else "РЕКВИЗИТЫ НЕ НАСТРОЕНЫ"
    )

    privat = (
        escape(PRIVATBANK_CARD)
        if PRIVATBANK_CARD
        else "РЕКВИЗИТЫ НЕ НАСТРОЕНЫ"
    )

    lines = [
        "💳 <b>РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ</b>",
        "",
        "⚫ <b>MONOBANK</b>",
        f"💳 <code>{mono}</code>",
        "",
        "🟢 <b>PRIVATBANK</b>",
        f"💳 <code>{privat}</code>",
    ]

    if amount_kop is None:
        lines.extend([
            "",
            "⚠️ Сначала оформи заказ — бот выдаст персональную сумму с копейками.",
        ])
    else:
        amount = format_amount(amount_kop)

        lines.extend([
            "",
            f"💰 <b>К ОПЛАТЕ: {amount} грн</b>",
            "",
            "🚨 <b>ВАЖНО! ПЕРЕВОДИТЕ ТОЧНО УКАЗАННУЮ СУММУ, ВКЛЮЧАЯ КОПЕЙКИ!</b>",
            "⚠️ <b>НЕ ОКРУГЛЯЙТЕ СУММУ И НЕ МЕНЯЙТЕ КОПЕЙКИ!</b>",
            "",
            "❗ <b>ИНАЧЕ ВАШ ПЛАТЁЖ МОЖЕТ БЫТЬ НЕ ИДЕНТИФИЦИРОВАН, И ЗАКАЗ НЕ БУДЕТ ВЫПОЛНЕН!</b>",
            "",
            "После оплаты дождитесь подтверждения администратора.",
        ])

    return "\n".join(lines)            [
                InlineKeyboardButton(
                    "❌ Заказ не выполнен",
                    callback_data=f"notdone_{order_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "🚫 Заказ отменён",
                    callback_data=f"cancelorder_{order_id}",
                )
            ],
        ])

        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=admin_text,
                    reply_markup=admin_keyboard,
                )
            except Exception:
                logging.exception(
                    "Не удалось отправить заказ администратору %s",
                    admin_id,
                )

        amount_text = format_amount(amount_kop)

        await query.message.reply_text(
            "✅ ЗАКАЗ СОЗДАН!\n\n"
            f"🧾 Номер заказа: {order_id}\n"
            f"📦 Товар: {product_name}\n"
            f"👤 Получатель: {username}\n\n"
            f"💰 К ОПЛАТЕ: {amount_text} грн\n\n"
            "🚨 ВАЖНО! ПЕРЕВЕДИ ТОЧНО УКАЗАННУЮ СУММУ, "
            "ВКЛЮЧАЯ КОПЕЙКИ!\n\n"
            "⚠️ НЕ ОКРУГЛЯЙ СУММУ И НЕ МЕНЯЙ КОПЕЙКИ, "
            "ИНАЧЕ ПЛАТЁЖ МОЖЕТ БЫТЬ НЕ ИДЕНТИФИЦИРОВАН!\n\n"
            f"{payment_text(amount_kop)}",
            parse_mode="HTML",
        )

        context.user_data.clear()

    elif data == "payment":
        await query.message.reply_text(
            payment_text(),
            parse_mode="HTML",
        )


# ================== ТЕКСТОВЫЕ СООБЩЕНИЯ ==================

async def get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user = update.effective_user

    # ---------- ПРИЧИНА ОТМЕНЫ ЗАКАЗА ----------

    if "admin_cancel_order_id" in context.user_data:
        if user.id not in ADMIN_IDS:
            return

        reason = (message.text or "").strip()

        if not reason:
            await message.reply_text(
                "Напиши причину отмены текстом."
            )
            return

        order_id = context.user_data.pop("admin_cancel_order_id")
        admin_order_message_id = context.user_data.pop(
            "admin_order_message_id", None
        )
        admin_order_chat_id = context.user_data.pop(
            "admin_order_chat_id", None
        )

        try:
            result = cancel_order_db(order_id)
        except Exception:
            logging.exception("Ошибка отмены заказа")

            await message.reply_text(
                "Не удалось отменить заказ из-за ошибки базы данных."
            )
            return

        if not result:
            await message.reply_text(
                "⚠️ Заказ уже обработан, отменён или не найден."
            )
            return

        buyer_chat_id = result[0]

        # Удаляем кнопки и показываем причину в исходном сообщении заказа.
        if admin_order_message_id and admin_order_chat_id:
            try:
                await context.bot.edit_message_text(
                    chat_id=admin_order_chat_id,
                    message_id=admin_order_message_id,
                    text=(
                        "🚫 ЗАКАЗ ОТМЕЧЕН КАК ОТМЕНЁН\n\n"
                        f"Причина: {reason}"
                    ),
                    reply_markup=None,
                )
            except Exception:
                logging.exception(
                    "Не удалось обновить сообщение заказа у администратора"
                )

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    "🚫 <b>ВАШ ЗАКАЗ ОТМЕНЁН</b>\n\n"
                    f"Причина: {escape(reason)}\n\n"
                    "Если вы уже оплатили заказ, "
                    "обратитесь в поддержку: @TYRE229."
                ),
                parse_mode="HTML",
            )

            await message.reply_text(
                f"✅ Заказ №{order_id} отменён. "
                "Покупатель уведомлён."
            )

        except Exception:
            logging.exception(
                "Не удалось уведомить покупателя об отмене"
            )

            await message.reply_text(
                f"Заказ №{order_id} отменён, "
                "но уведомление покупателю отправить не удалось."
            )

        return

    # ---------- РАССЫЛКА ----------

    if context.user_data.get("broadcast_mode"):
        if user.id not in ADMIN_IDS:
            return

        broadcast_text = (message.text or "").strip()

        if not broadcast_text:
            await message.reply_text(
                "Сообщение пустое. Напиши текст."
            )
            return

        context.user_data.pop("broadcast_mode", None)

        try:
            users = get_active_users()
        except Exception:
            logging.exception("Не удалось получить список пользователей")

            await message.reply_text(
                "Не удалось загрузить список получателей."
            )
            return

        sent = 0
        failed = 0

        status_message = await message.reply_text(
            f"📢 Начинаю рассылку. Получателей: {len(users)}"
        )

        for user_id, chat_id in users:
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=broadcast_text,
                )
                sent += 1
                await asyncio.sleep(0.05)

            except RetryAfter as error:
                delay = error.retry_after

                if hasattr(delay, "total_seconds"):
                    delay = delay.total_seconds()

                await asyncio.sleep(float(delay) + 1)

                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=broadcast_text,
                    )
                    sent += 1

                except Forbidden:
                    unsubscribe_user(user_id)
                    failed += 1

                except Exception:
                    failed += 1
                    logging.exception("Ошибка повторной отправки")

            except Forbidden:
                unsubscribe_user(user_id)
                failed += 1

            except Exception:
                failed += 1
                logging.exception("Ошибка рассылки")

        await status_message.edit_text(
            "✅ Рассылка завершена!\n\n"
            f"📨 Успешно отправлено: {sent}\n"
            f"❌ Не отправлено: {failed}\n"
            f"👥 Всего получателей: {len(users)}"
        )
        return

    # ---------- СОБСТВЕННОЕ КОЛИЧЕСТВО ЗВЁЗД ----------

    if context.user_data.get("step") == "custom_stars":
        raw_count = (message.text or "").strip().replace(" ", "")

        if not raw_count.isdigit():
            await message.reply_text(
                "❌ Введи количество звёзд целым числом, например 125."
            )
            return

        custom_stars = int(raw_count)

        if custom_stars < 50:
            await message.reply_text(
                "❌ Минимальное количество — 50 звёзд."
            )
            return

        if custom_stars > 100000:
            await message.reply_text(
                "❌ Максимальное количество — 100000 звёзд."
            )
            return

        custom_price = round(
            custom_stars * CUSTOM_PRICE_PER_STAR
        )

        context.user_data.update({
            "step": "username",
            "product_type": "stars",
            "stars": custom_stars,
            "price": custom_price,
            "product_name": f"{custom_stars} ⭐",
            "product_details": (
                f"{custom_stars} ⭐ (своё количество, 0,80 грн/звезда)"
            ),
        })

        await message.reply_text(
            f"Ты выбрал {custom_stars} ⭐ за {custom_price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )
        return

    # ---------- ПОЛУЧЕНИЕ USERNAME ----------

    if context.user_data.get("step") != "username":
        return

    username = (message.text or "").strip()

    if not re.fullmatch(r"@?[A-Za-z0-9_]{5,32}", username):
        await message.reply_text(
            "❌ Неверный username. Попробуй ещё раз."
        )
        return

    if not username.startswith("@"):
        username = "@" + username

    context.user_data["buyer_username"] = username
    context.user_data["step"] = "confirm"

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Подтвердить заказ",
                callback_data="confirm",
            )
        ],
        [
            InlineKeyboardButton(
                "❌ Отменить",
                callback_data="cancel",
            )
        ],
    ])

    await message.reply_text(
        "📋 ПРОВЕРЬ ЗАКАЗ:\n\n"
        f"Товар: {context.user_data['product_name']}\n"
        f"Детали: {context.user_data.get('product_details', '')}\n"
        f"💰 Цена без копеек: {context.user_data['price']} грн\n"
        f"👤 Username получателя: {username}\n\n"
        "После подтверждения бот назначит точную сумму с копейками.\n"
        "Всё правильно?",
        reply_markup=keyboard,
    )


# ================== ОТМЕНА ОФОРМЛЕНИЯ ==================

async def cancel_order(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query
    await query.answer()

    context.user_data.clear()

    await query.message.reply_text(
        "Заказ отменён.",
        reply_markup=main_menu(),
    )


# ================== ОБРАБОТЧИК ОШИБОК ==================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):
    logging.error(
        "Ошибка при обработке обновления",
        exc_info=context.error,
    )


# ================== ЗАПУСК ==================

def main():
    if not TOKEN:
        raise ValueError(
            "Не задан BOT_TOKEN в Variables Railway"
        )

    if not ADMIN_IDS:
        raise ValueError(
            "Не заданы ADMIN_IDS или ADMIN_CHAT_ID в Variables Railway"
        )

    if not DATABASE_URL:
        raise ValueError(
            "Не задан DATABASE_URL в Variables Railway"
        )

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_id))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("cancelbroadcast", cancel_broadcast))
    app.add_handler(CommandHandler("stop", stop_broadcasts))

    app.add_handler(CallbackQueryHandler(
        cancel_order,
        pattern="^cancel$",
    ))

    app.add_handler(CallbackQueryHandler(buttons))

    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        get_text,
    ))

    app.add_error_handler(error_handler)

    logging.info("TYRE229 STARS запускается через Telegram Polling")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        bootstrap_retries=5,
    )


if __name__ == "__main__":
    main()# ================== ТЕКСТОВЫЕ СООБЩЕНИЯ ==================

async def get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user = update.effective_user

    # ---------- ПРИЧИНА ОТМЕНЫ ЗАКАЗА ----------

    if "admin_cancel_order_id" in context.user_data:
        if user.id not in ADMIN_IDS:
            return

        reason = (message.text or "").strip()

        if not reason:
            await message.reply_text(
                "Напиши причину отмены текстом."
            )
            return

        order_id = context.user_data.pop("admin_cancel_order_id")
        admin_order_message_id = context.user_data.pop(
            "admin_order_message_id", None
        )
        admin_order_chat_id = context.user_data.pop(
            "admin_order_chat_id", None
        )

        try:
            result = cancel_order_db(order_id)
        except Exception:
            logging.exception("Ошибка отмены заказа")

            await message.reply_text(
                "Не удалось отменить заказ из-за ошибки базы данных."
            )
            return

        if not result:
            await message.reply_text(
                "⚠️ Заказ уже обработан, отменён или не найден."
            )
            return

        buyer_chat_id = result[0]

        if admin_order_message_id and admin_order_chat_id:
            try:
                await context.bot.edit_message_text(
                    chat_id=admin_order_chat_id,
                    message_id=admin_order_message_id,
                    text=(
                        "🚫 ЗАКАЗ ОТМЕЧЕН КАК ОТМЕНЁН\n\n"
                        f"Причина: {reason}"
                    ),
                    reply_markup=None,
                )
            except Exception:
                logging.exception(
                    "Не удалось обновить сообщение заказа у администратора"
                )

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    "🚫 <b>ВАШ ЗАКАЗ ОТМЕНЁН</b>\n\n"
                    f"Причина: {escape(reason)}\n\n"
                    "Если вы уже оплатили заказ, "
                    "обратитесь в поддержку: @TYRE229."
                ),
                parse_mode="HTML",
            )

            await message.reply_text(
                f"✅ Заказ №{order_id} отменён. "
                "Покупатель уведомлён."
            )

        except Exception:
            logging.exception(
                "Не удалось уведомить покупателя об отмене"
            )

            await message.reply_text(
                f"Заказ №{order_id} отменён, "
                "но уведомление покупателю отправить не удалось."
            )

        return

    # ---------- РАССЫЛКА ----------

    if context.user_data.get("broadcast_mode"):
        if user.id not in ADMIN_IDS:
            return

        broadcast_text = (message.text or "").strip()

        if not broadcast_text:
            await message.reply_text(
                "Сообщение пустое. Напиши текст."
            )
            return

        context.user_data.pop("broadcast_mode", None)

        try:
            users = get_active_users()
        except Exception:
            logging.exception("Не удалось получить список пользователей")

            await message.reply_text(
                "Не удалось загрузить список получателей."
            )
            return

        sent = 0
        failed = 0

        status_message = await message.reply_text(
            f"📢 Начинаю рассылку. Получателей: {len(users)}"
        )

        for user_id, chat_id in users:
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=broadcast_text,
                )
                sent += 1
                await asyncio.sleep(0.05)

            except RetryAfter as error:
                delay = error.retry_after

                if hasattr(delay, "total_seconds"):
                    delay = delay.total_seconds()

                await asyncio.sleep(float(delay) + 1)

                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=broadcast_text,
                    )
                    sent += 1

                except Forbidden:
                    unsubscribe_user(user_id)
                    failed += 1

                except Exception:
                    failed += 1
                    logging.exception("Ошибка повторной отправки")

            except Forbidden:
                unsubscribe_user(user_id)
                failed += 1

            except Exception:
                failed += 1
                logging.exception("Ошибка рассылки")

        await status_message.edit_text(
            "✅ Рассылка завершена!\n\n"
            f"📨 Успешно отправлено: {sent}\n"
            f"❌ Не отправлено: {failed}\n"
            f"👥 Всего получателей: {len(users)}"
        )
        return

    # ---------- СОБСТВЕННОЕ КОЛИЧЕСТВО ЗВЁЗД ----------

    if context.user_data.get("step") == "custom_stars":
        raw_count = (message.text or "").strip().replace(" ", "")

        if not raw_count.isdigit():
            await message.reply_text(
                "❌ Введи количество звёзд целым числом, например 125."
            )
            return

        custom_stars = int(raw_count)

        if custom_stars < 50:
            await message.reply_text(
                "❌ Минимальное количество — 50 звёзд."
            )
            return

        if custom_stars > 100000:
            await message.reply_text(
                "❌ Максимальное количество — 100000 звёзд."
            )
            return

        custom_price = round(
            custom_stars * CUSTOM_PRICE_PER_STAR
        )

        context.user_data.update({
            "step": "username",
            "product_type": "stars",
            "stars": custom_stars,
            "price": custom_price,
            "product_name": f"{custom_stars} ⭐",
            "product_details": (
                f"{custom_stars} ⭐ (своё количество, 0,80 грн/звезда)"
            ),
        })

        await message.reply_text(
            f"Ты выбрал {custom_stars} ⭐ за {custom_price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )
        return

    # ---------- ПОЛУЧЕНИЕ USERNAME ----------

    if context.user_data.get("step") != "username":
        return

    username = (message.text or "").strip()

    if not re.fullmatch(r"@?[A-Za-z0-9_]{5,32}", username):
        await message.reply_text(
            "❌ Неверный username. Попробуй ещё раз."
        )
        return

    if not username.startswith("@"):
        username = "@" + username

    context.user_data["buyer_username"] = username
    context.user_data["step"] = "confirm"

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Подтвердить заказ",
                callback_data="confirm",
            )
        ],
        [
            InlineKeyboardButton(
                "❌ Отменить",
                callback_data="cancel",
            )
        ],
    ])

    await message.reply_text(
        "📋 ПРОВЕРЬ ЗАКАЗ:\n\n"
        f"Товар: {context.user_data['product_name']}\n"
        f"Детали: {context.user_data.get('product_details', '')}\n"
        f"💰 Цена без копеек: {context.user_data['price']} грн\n"
        f"👤 Username получателя: {username}\n\n"
        "После подтверждения бот назначит точную сумму с копейками.\n"
        "Всё правильно?",
        reply_markup=keyboard,
    )


# ================== ОТМЕНА ОФОРМЛЕНИЯ ==================

async def cancel_order(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query
    await query.answer()

    context.user_data.clear()

    await query.message.reply_text(
        "Заказ отменён.",
        reply_markup=main_menu(),
    )


# ================== ОБРАБОТЧИК ОШИБОК ==================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):
    logging.error(
        "Ошибка при обработке обновления",
        exc_info=context.error,
    )


# ================== ЗАПУСК ==================

def main():
    if not TOKEN:
        raise ValueError(
            "Не задан BOT_TOKEN в Variables Railway"
        )

    if not ADMIN_IDS:
        raise ValueError(
            "Не заданы ADMIN_IDS или ADMIN_CHAT_ID в Variables Railway"
        )

    if not DATABASE_URL:
        raise ValueError(
            "Не задан DATABASE_URL в Variables Railway"
        )

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_id))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("cancelbroadcast", cancel_broadcast))
    app.add_handler(CommandHandler("stop", stop_broadcasts))

    app.add_handler(CallbackQueryHandler(
        cancel_order,
        pattern="^cancel$",
    ))

    app.add_handler(CallbackQueryHandler(buttons))

    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        get_text,
    ))

    app.add_error_handler(error_handler)

    logging.info("TYRE229 STARS запускается через Telegram Polling")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        bootstrap_retries=5,
    )


if __name__ == "__main__":
    main()
