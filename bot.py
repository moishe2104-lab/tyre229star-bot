import os
import re
import asyncio
import logging
import secrets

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

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

MONOBANK_CARD = os.getenv("MONOBANK_CARD", "").strip()
PRIVATBANK_CARD = os.getenv("PRIVATBANK_CARD", "").strip()
PUMB_CARD = os.getenv("PUMB_CARD", "").strip()

RENDER_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
PORT = int(os.getenv("PORT", "10000"))
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "tyre229-webhook").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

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
    ("🧸 Мишка", 13, 12),
    ("🌹 Роза", 21, 20),
    ("🚀 Ракета", 43, 38),
    ("🏆 Кубок", 85, 70),
]


# ---------------- DATABASE ----------------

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

        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS stars INTEGER NOT NULL DEFAULT 0"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS base_price INTEGER NOT NULL DEFAULT 0"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS amount_kop INTEGER NOT NULL DEFAULT 0"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS username TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending'"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_type TEXT NOT NULL DEFAULT 'stars'"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_name TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_details TEXT NOT NULL DEFAULT ''"
        )

        conn.execute(
            "UPDATE orders SET status = 'pending' WHERE status = 'processing'"
        )

    logging.info("База данных готова")


def save_user(user_id, chat_id):
    with db_connect() as conn:
        conn.execute("""
            INSERT INTO users (user_id, chat_id, active)
            VALUES (%s, %s, TRUE)
            ON CONFLICT (user_id) DO UPDATE
            SET chat_id = EXCLUDED.chat_id, active = TRUE
        """, (user_id, chat_id))


def unsubscribe_user(user_id):
    with db_connect() as conn:
        conn.execute(
            "UPDATE users SET active = FALSE WHERE user_id = %s",
            (user_id,),
        )


def get_active_users():
    with db_connect() as conn:
        return conn.execute(
            "SELECT user_id, chat_id FROM users WHERE active = TRUE"
        ).fetchall()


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

        # ИСПРАВЛЕНО: %% — экранированный знак процента для Psycopg.
        rows = conn.execute("""
            SELECT amount_kop %% 100
            FROM orders
            WHERE base_price = %s
              AND status IN ('pending', 'processing')
        """, (price,)).fetchall()

        used_kopecks = {int(row[0]) for row in rows}
        available = [
            n for n in range(1, 100)
            if n not in used_kopecks
        ]

        if not available:
            raise RuntimeError(
                "Все варианты копеек для этой цены заняты. Попробуй позже."
            )

        amount_kop = price * 100 + secrets.choice(available)

        row = conn.execute("""
            INSERT INTO orders (
                user_id, chat_id, stars, base_price, amount_kop,
                username, status, product_type, product_name,
                product_details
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


def get_user_orders(user_id, limit=10):
    with db_connect() as conn:
        return conn.execute("""
            SELECT id, product_name, amount_kop, status
            FROM orders
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT %s
        """, (user_id, limit)).fetchall()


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
        conn.execute(
            "UPDATE orders SET status = %s WHERE id = %s",
            (status, order_id),
        )


# ---------------- MENUS ----------------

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


def format_amount(amount_kop):
    return f"{amount_kop // 100},{amount_kop % 100:02d}"


def payment_text(amount_kop=None):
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

    if amount_kop is None:
        lines.extend([
            "",
            "⚠️ Сначала оформи заказ и получи точную сумму с копейками.",
            "Не оплачивай произвольную сумму.",
        ])
    else:
        amount = format_amount(amount_kop)

        lines.extend([
            "",
            f"💰 К ОПЛАТЕ: {amount} грн",
            "",
            "🚨 ВАЖНО! ОПЛАЧИВАЙ ИМЕННО УКАЗАННУЮ СУММУ С КОПЕЙКАМИ!",
            "⚠️ Если отправить сумму без копеек или с другой суммой,",
            "заказ может не получиться идентифицировать.",
            f"Например: {amount} грн — отправляй ровно {amount} грн.",
            "",
            "После оплаты дождись подтверждения администратора.",
        ])

    return "\n".join(lines)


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
        InlineKeyboardButton("❌ Отмена", callback_data="cancel")
    ])

    return InlineKeyboardMarkup(keyboard)


def gifts_keyboard():
    keyboard = [
        [InlineKeyboardButton(
            f"{name} — {stars} ⭐ — {price} грн",
            callback_data=f"gift_{index}",
        )]
        for index, (name, stars, price) in enumerate(GIFTS)
    ]

    keyboard.append([
        InlineKeyboardButton("❌ Отмена", callback_data="cancel")
    ])

    return InlineKeyboardMarkup(keyboard)


# ---------------- COMMANDS ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    save_user(
        update.effective_user.id,
        update.effective_chat.id,
    )

    await update.message.reply_text(
        "⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Здесь ты можешь купить Telegram Stars и подарки.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(),
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


async def stop_broadcasts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    unsubscribe_user(update.effective_user.id)

    await update.message.reply_text(
        "Ты отписался от рассылок. Чтобы снова подписаться, нажми /start."
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_CHAT_ID:
        await update.message.reply_text(
            "⛔ Эта команда доступна только админу."
        )
        return

    context.user_data["broadcast_mode"] = True

    await update.message.reply_text(
        "📢 Отправь текст рассылки одним сообщением.\n"
        "Для отмены напиши /cancelbroadcast."
    )


async def cancel_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("broadcast_mode", None)
    await update.message.reply_text("Рассылка отменена.")


# ---------------- BUTTONS ----------------

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    user = update.effective_user

    if data.startswith("done_"):
        if user.id != ADMIN_CHAT_ID:
            await query.answer(
                "Эта кнопка доступна только администратору.",
                show_alert=True,
            )
            return

        await query.answer()

        try:
            order_id = int(data.split("_", 1)[1])
        except ValueError:
            return

        order = start_order_completion(order_id)

        if not order:
            await query.message.reply_text(
                "Этот заказ уже выполнен или не найден."
            )
            return

        _, buyer_chat_id, _ = order

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    "✅ Ваш заказ выполнен!\n\n"
                    "Спасибо, что воспользовались нашим сервисом "
                    "TYRE229 STARS! ⭐\n\n"
                    "Пришлите, пожалуйста, фото полученных звёзд "
                    "или подарка и свой отзыв в личные сообщения: "
                    "@TYRE229.\n\n"
                    "Будем благодарны за вашу оценку! ❤️"
                ),
            )
        except Exception:
            set_order_status(order_id, "pending")
            logging.exception("Не удалось уведомить покупателя")

            await query.message.reply_text(
                "Не удалось уведомить покупателя. "
                "Заказ оставлен в ожидании."
            )
            return

        set_order_status(order_id, "completed")

        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass

        await query.message.reply_text(
            f"Заказ №{order_id} отмечен выполненным."
        )
        return

    await query.answer()

    if data == "price":
        lines = ["⭐ ПРАЙС TYRE229 STARS", ""]

        lines.extend(
            f"{stars} ⭐ — {price} грн"
            for stars, price in PRICES.items()
        )

        await query.message.reply_text("\n".join(lines))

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

    elif data.startswith("stars_"):
        try:
            stars = int(data.split("_", 1)[1])
        except ValueError:
            return

        if stars not in PRICES:
            await query.message.reply_text(
                "Такого количества нет в прайсе."
            )
            return

        context.user_data.clear()
        context.user_data.update({
            "step": "username",
            "product_type": "stars",
            "stars": stars,
            "price": PRICES[stars],
            "product_name": f"{stars} ⭐",
            "product_details": f"{stars} ⭐",
        })

        await query.message.reply_text(
            f"Ты выбрал {stars} ⭐ за {PRICES[stars]} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data.startswith("gift_"):
        try:
            gift_index = int(data.split("_", 1)[1])
            gift_name, gift_stars, gift_price = GIFTS[gift_index]
        except (ValueError, IndexError):
            await query.message.reply_text(
                "Такого подарка нет в списке."
            )
            return

        context.user_data.clear()
        context.user_data.update({
            "step": "username",
            "product_type": "gift",
            "stars": gift_stars,
            "price": gift_price,
            "product_name": gift_name,
            "product_details": f"{gift_stars} ⭐",
        })

        await query.message.reply_text(
            f"Ты выбрал {gift_name} ({gift_stars} ⭐) "
            f"за {gift_price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data == "confirm":
        if context.user_data.get("step") != "confirm":
            await query.message.reply_text(
                "Начни оформление заказа заново: /start"
            )
            return

        username = context.user_data.get("buyer_username")
        product_type = context.user_data.get("product_type")
        product_name = context.user_data.get("product_name")
        product_details = context.user_data.get("product_details", "")
        stars = context.user_data.get("stars")
        price = context.user_data.get("price")

        if (
            not username
            or not product_name
            or price is None
            or stars is None
        ):
            await query.message.reply_text(
                "Начни оформление заказа заново: /start"
            )
            return

        try:
            order_id, amount_kop = create_order(
                user_id=user.id,
                chat_id=query.message.chat_id,
                username=username,
                stars=stars,
                price=price,
                product_type=product_type,
                product_name=product_name,
                product_details=product_details,
            )
        except RuntimeError as error:
            await query.message.reply_text(str(error))
            return
        except Exception:
            logging.exception("Не удалось сохранить заказ в PostgreSQL")
            await query.message.reply_text(
                "Не удалось оформить заказ из-за ошибки базы данных. "
                "Попробуй позже."
            )
            return

        admin_text = (
            "🛒 НОВЫЙ ЗАКАЗ TYRE229 STARS!\n\n"
            f"🧾 Заказ №{order_id}\n"
            f"Товар: {product_name}\n"
            f"Детали: {product_details}\n"
            f"💰 Базовая цена: {price} грн\n"
            f"💳 К оплате: {format_amount(amount_kop)} грн\n"
            f"👤 Получатель: {username}\n"
            f"🆔 Покупатель: {user.id}\n"
            f"📱 Имя: {user.full_name}\n\n"
            "Проверь оплату и выполнение заказа вручную."
        )

        admin_keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "✅ Заказ выполнен",
                callback_data=f"done_{order_id}",
            )
        ]])

        # Под сообщением с реквизитами кнопок нет.
        await query.message.reply_text(
            f"✅ Заказ №{order_id} оформлен!\n\n"
            f"Товар: {product_name}\n"
            f"Получатель: {username}\n\n"
            + payment_text(amount_kop)
        )

        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=admin_text,
                reply_markup=admin_keyboard,
            )
        except Exception:
            logging.exception("Не удалось отправить заказ администратору")

        context.user_data.clear()

    elif data == "cancel":
        context.user_data.clear()

        await query.message.reply_text(
            "Заказ отменён.",
            reply_markup=main_menu(),
        )

    elif data == "orders":
        try:
            rows = get_user_orders(user.id)
        except Exception:
            logging.exception("Не удалось получить заказы пользователя")
            await query.message.reply_text(
                "Не удалось загрузить заказы. Попробуй позже."
            )
            return

        if not rows:
            await query.message.reply_text("У тебя пока нет заказов.")
            return

        lines = ["📦 ТВОИ ЗАКАЗЫ", ""]

        for order_id, name, amount, status in reversed(rows):
            status_text = (
                "✅ Выполнен"
                if status == "completed"
                else "⏳ Ожидает выполнения"
            )

            lines.append(
                f"№{order_id} — {name} — "
                f"{format_amount(amount)} грн — {status_text}"
            )

        await query.message.reply_text("\n".join(lines))

    elif data == "payment":
        await query.message.reply_text(payment_text())


# ---------------- TEXT AND BROADCAST ----------------

async def get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user = update.effective_user

    if context.user_data.get("broadcast_mode"):
        if user.id != ADMIN_CHAT_ID:
            return

        broadcast_text = (message.text or "").strip()

        if not broadcast_text:
            await message.reply_text("Сообщение пустое. Напиши текст.")
            return

        context.user_data.pop("broadcast_mode", None)

        try:
            users = get_active_users()
        except Exception:
            logging.exception("Не удалось получить список подписчиков")
            await message.reply_text(
                "Не удалось загрузить список получателей из базы данных."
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
                    logging.exception("Ошибка повторной отправки рассылки")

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
        [InlineKeyboardButton(
            "✅ Подтвердить заказ",
            callback_data="confirm",
        )],
        [InlineKeyboardButton(
            "❌ Отменить",
            callback_data="cancel",
        )],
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


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logging.error(
        "Ошибка при обработке обновления",
        exc_info=context.error,
    )


# ---------------- RENDER WEBHOOK ----------------

def main():
    if not TOKEN:
        raise ValueError("Не задан BOT_TOKEN в Environment Render")

    if not ADMIN_CHAT_ID:
        raise ValueError("Не задан ADMIN_CHAT_ID в Environment Render")

    if not DATABASE_URL:
        raise ValueError("Не задан DATABASE_URL в Environment Render")

    if not RENDER_HOSTNAME:
        raise ValueError("Render не передал RENDER_EXTERNAL_HOSTNAME")

    if not WEBHOOK_SECRET:
        raise ValueError("Не задан WEBHOOK_SECRET в Environment Render")

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", WEBHOOK_SECRET):
        raise ValueError(
            "WEBHOOK_SECRET: используй только A-Z, a-z, 0-9, _ и -"
        )

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", WEBHOOK_PATH):
        raise ValueError("WEBHOOK_PATH содержит недопустимые символы")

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

    app.add_error_handler(error_handler)

    webhook_url = f"https://{RENDER_HOSTNAME}/{WEBHOOK_PATH}"

    logging.info(
        "TYRE229 STARS запускается через Webhook на порту %s",
        PORT,
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=webhook_url,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        bootstrap_retries=5,
    )


if __name__ == "__main__":
    main()
