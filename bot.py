
import os
import re
import asyncio
import logging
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

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

MONOBANK_CARD = os.getenv("MONOBANK_CARD", "")
PRIVATBANK_CARD = os.getenv("PRIVATBANK_CARD", "")
PUMB_CARD = os.getenv("PUMB_CARD", "")

RENDER_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME")
PORT = int(os.getenv("PORT", "10000"))
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "tyre229-webhook")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

# ---------- PRICES ----------

PRICES = {
    50: 40,
    75: 60,
    100: 78,
    150: 120,
    200: 160,
    250: 196,
    300: 235,
    400: 310,
    500: 400,
    750: 590,
    1000: 800,
}

GIFTS = [
    ("🧸 Мишка", "13 ⭐", "12 грн"),
    ("🌹 Роза", "21 ⭐", "20 грн"),
    ("🚀 Ракета", "43 ⭐", "38 грн"),
    ("🏆 Кубок", "85 ⭐", "70 грн"),
]

# ---------- DATABASE ----------

def init_db():
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                active BOOLEAN NOT NULL DEFAULT TRUE
            )
        """)
    logging.info("База данных готова")


def save_user(user_id, chat_id):
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("""
            INSERT INTO users (user_id, chat_id, active)
            VALUES (%s, %s, TRUE)
            ON CONFLICT (user_id)
            DO UPDATE SET
                chat_id = EXCLUDED.chat_id,
                active = TRUE
        """, (user_id, chat_id))


def unsubscribe_user(user_id):
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            "UPDATE users SET active = FALSE WHERE user_id = %s",
            (user_id,),
        )


def get_active_users():
    with psycopg.connect(DATABASE_URL) as conn:
        return conn.execute(
            "SELECT user_id, chat_id FROM users WHERE active = TRUE"
        ).fetchall()


def deactivate_user(user_id):
    unsubscribe_user(user_id)


# ---------- MENU ----------

def main_menu():
    keyboard = [
        [InlineKeyboardButton("⭐ Купить звёзды", callback_data="buy")],
        [InlineKeyboardButton("🎁 Купить подарки", callback_data="gifts")],
        [InlineKeyboardButton("💰 Прайс", callback_data="price")],
        [InlineKeyboardButton("📦 Мои заказы", callback_data="orders")],
        [InlineKeyboardButton("💳 Реквизиты банков", callback_data="payment")],
        [InlineKeyboardButton("💬 Поддержка", url="https://t.me/TYRE229")],
        [InlineKeyboardButton("⭐ Отзывы", url="https://t.me/OTZYVYTYRE229")],
    ]
    return InlineKeyboardMarkup(keyboard)


def payment_text():
    banks = [
        ("⚫ Monobank", MONOBANK_CARD),
        ("🟦 PrivatBank", PRIVATBANK_CARD),
        ("🟢 PUMB", PUMB_CARD),
    ]

    lines = ["💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ", ""]

    for bank_name, card in banks:
        if card:
            lines.append(f"{bank_name}: {card}")
        else:
            lines.append(f"{bank_name}: реквизиты не настроены")

    lines.extend([
        "",
        "💸 После оплаты отправь квитанцию в личные сообщения: @TYRE229",
        "",
        "⭐ После получения звёзд отправь скриншот и отзыв: @TYRE229.",
    ])

    return "\n".join(lines)


def gifts_text():
    lines = ["🎁 ПРАЙС НА ПОДАРКИ TYRE229 STARS", ""]

    for name, stars, price in GIFTS:
        lines.append(f"{name} — {stars} — {price}")

    return "\n".join(lines)


# ---------- COMMANDS ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    user = update.effective_user
    chat = update.effective_chat

    save_user(user.id, chat.id)

    await update.message.reply_text(
        "⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Здесь ты можешь купить Telegram Stars по выгодным ценам.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(),
    )


async def stop_broadcasts(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    unsubscribe_user(update.effective_user.id)

    await update.message.reply_text(
        "Ты отписался от рассылок. Чтобы снова подписаться, нажми /start."
    )


async def broadcast(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id != ADMIN_CHAT_ID:
        await update.message.reply_text(
            "⛔ Эта команда доступна только админу."
        )
        return

    context.user_data["broadcast_mode"] = True

    await update.message.reply_text(
        "📢 Отправь текст рассылки одним сообщением.\n\n"
        "Для отмены напиши /cancelbroadcast."
    )


async def cancel_broadcast(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    context.user_data.pop("broadcast_mode", None)
    await update.message.reply_text("Рассылка отменена.")


# ---------- PRICE AND ORDERS ----------

async def show_price(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    lines = ["⭐ ПРАЙС TYRE229 STARS", ""]

    for stars, price in PRICES.items():
        lines.append(f"{stars} ⭐ — {price} грн 💸")

    await update.callback_query.message.reply_text("\n".join(lines))


async def buttons(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "price":
        await show_price(update, context)

    elif data == "gifts":
        await query.message.reply_text(gifts_text())

    elif data == "buy":
        keyboard = []
        values = list(PRICES.keys())

        for i in range(0, len(values), 2):
            row = [
                InlineKeyboardButton(
                    f"{v} ⭐ — {PRICES[v]} грн 💸",
                    callback_data=f"stars_{v}",
                )
                for v in values[i:i + 2]
            ]
            keyboard.append(row)

        keyboard.append([
            InlineKeyboardButton("❌ Отмена", callback_data="cancel")
        ])

        await query.message.reply_text(
            "⭐ Выбери количество звёзд:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    elif data.startswith("stars_"):
        try:
            stars = int(data.split("_", 1)[1])
        except ValueError:
            await query.message.reply_text("Неверное количество звёзд.")
            return

        if stars not in PRICES:
            await query.message.reply_text(
                "Такого количества нет в прайсе."
            )
            return

        context.user_data["stars"] = stars
        context.user_data["step"] = "username"

        await query.message.reply_text(
            f"Ты выбрал {stars} ⭐ за {PRICES[stars]} грн 💸\n\n"
            "Теперь отправь свой Telegram username.\n"
            "Например: @username"
        )

    elif data == "confirm":
        stars = context.user_data.get("stars")
        username = context.user_data.get("buyer_username")

        if not stars or not username:
            await query.message.reply_text(
                "Начни оформление заказа заново: /start"
            )
            return

        user = update.effective_user

        order = (
            "🛒 НОВЫЙ ЗАКАЗ TYRE229 STARS!\n\n"
            f"⭐ Количество: {stars}\n"
            f"💰 Цена: {PRICES[stars]} грн\n"
            f"👤 Получатель: {username}\n"
            f"🆔 Покупатель: {user.id}\n"
            f"📱 Имя: {user.full_name}"
        )

        # Под сообщением с реквизитами кнопок больше нет
        await query.message.reply_text(
            "✅ Заказ оформлен!\n\n" + payment_text()
        )

        if ADMIN_CHAT_ID:
            try:
                await context.bot.send_message(
                    chat_id=ADMIN_CHAT_ID,
                    text=order,
                )
            except Exception:
                logging.exception("Не удалось отправить заказ админу")

        context.user_data.clear()

    elif data == "cancel":
        context.user_data.clear()

        await query.message.reply_text(
            "Заказ отменён.",
            reply_markup=main_menu(),
        )

    elif data == "orders":
        await query.message.reply_text(
            "📦 Твои заказы оформляются через кнопку «Купить звёзды»."
        )

    elif data == "payment":
        await query.message.reply_text(payment_text())


# ---------- TEXT AND BROADCAST ----------

async def get_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    message = update.message
    user = update.effective_user

    if context.user_data.get("broadcast_mode"):
        if user.id != ADMIN_CHAT_ID:
            return

        text = message.text.strip()

        if not text:
            await message.reply_text("Сообщение пустое. Напиши текст.")
            return

        context.user_data.pop("broadcast_mode", None)

        users = get_active_users()
        sent = 0
        failed = 0

        status = await message.reply_text(
            f"📢 Начинаю рассылку. Получателей: {len(users)}"
        )

        for user_id, chat_id in users:
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                )
                sent += 1
                await asyncio.sleep(0.05)

            except RetryAfter as error:
                await asyncio.sleep(error.retry_after + 1)

                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=text,
                    )
                    sent += 1
                except Exception:
                    failed += 1
                    logging.exception("Ошибка повторной отправки")

            except Forbidden:
                deactivate_user(user_id)
                failed += 1

            except Exception:
                failed += 1
                logging.exception("Ошибка рассылки")

        await status.edit_text(
            "✅ Рассылка завершена!\n\n"
            f"📨 Успешно отправлено: {sent}\n"
            f"❌ Не отправлено: {failed}\n"
            f"👥 Всего получателей: {len(users)}"
        )
        return

    # Оформление заказа
    if context.user_data.get("step") != "username":
        return

    username = message.text.strip()

    if not re.fullmatch(r"@?[A-Za-z0-9_]{5,32}", username):
        await message.reply_text(
            "❌ Неверный username. Попробуй ещё раз."
        )
        return

    if not username.startswith("@"):
        username = "@" + username

    context.user_data["buyer_username"] = username
    context.user_data["step"] = "confirm"

    stars = context.user_data["stars"]
    price = PRICES[stars]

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
        "📋 Проверь заказ:\n\n"
        f"⭐ Количество: {stars}\n"
        f"💰 Цена: {price} грн\n"
        f"👤 Username: {username}\n\n"
        "Всё правильно?",
        reply_markup=keyboard,
    )


async def get_id(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


# ---------- START BOT ----------

def main():
    if not TOKEN:
        raise ValueError("Не задан BOT_TOKEN")

    if not ADMIN_CHAT_ID:
        raise ValueError("Не задан ADMIN_CHAT_ID")

    if not DATABASE_URL:
        raise ValueError("Не задан DATABASE_URL")

    if not RENDER_HOSTNAME:
        raise ValueError("Render не передал RENDER_EXTERNAL_HOSTNAME")

    if not WEBHOOK_SECRET:
        raise ValueError("Не задан WEBHOOK_SECRET")

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", WEBHOOK_SECRET):
        raise ValueError("WEBHOOK_SECRET содержит недопустимые символы")

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_id))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("cancelbroadcast", cancel_broadcast))
    app.add_handler(CommandHandler("stop", stop_broadcasts))

    app.add_handler(CallbackQueryHandler(buttons))

    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        get_text,
    ))

    webhook_url = f"https://{RENDER_HOSTNAME}/{WEBHOOK_PATH}"

    logging.info("TYRE229 STARS запускается через Webhook")

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=webhook_url,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
