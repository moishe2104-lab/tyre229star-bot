
import os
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

TOKEN = os.getenv("BOT_TOKEN", "").strip()


def load_admin_ids():
    raw_ids = os.getenv("ADMIN_IDS", "").strip()
    if raw_ids:
        try:
            return {
                int(value.strip())
                for value in raw_ids.split(",")
                if value.strip()
            }
        except ValueError as error:
            raise ValueError(
                "ADMIN_IDS должен содержать Telegram ID через запятую"
            ) from error

    legacy_id = os.getenv("ADMIN_CHAT_ID", "0").strip()
    return {int(legacy_id)} if legacy_id and legacy_id != "0" else set()


ADMIN_IDS = load_admin_ids()
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
MONOBANK_CARD = os.getenv("MONOBANK_CARD", "").strip()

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
    250: 200,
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
    if not DATABASE_URL:
        raise RuntimeError("Не задан DATABASE_URL")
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
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_type TEXT NOT NULL DEFAULT 'stars'"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_name TEXT NOT NULL DEFAULT ''"
        )
        conn.execute(
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_details TEXT NOT NULL DEFAULT ''"
        )


def register_user(user_id: int, chat_id: int):
    with db_connect() as conn:
        conn.execute("""
            INSERT INTO users (user_id, chat_id, active)
            VALUES (%s, %s, TRUE)
            ON CONFLICT (user_id)
            DO UPDATE SET chat_id = EXCLUDED.chat_id, active = TRUE
        """, (user_id, chat_id))


def unsubscribe_user(user_id: int):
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
    stars,
    base_price,
    username,
    product_type,
    product_name,
    product_details,
):
    with db_connect() as conn:
        # Serialize amount allocation so two orders cannot get
        # the same kopeck amount at the same time.
        conn.execute("SELECT pg_advisory_xact_lock(2292026)")

        # Generate a unique amount in kopecks for this pending order.
        used_amounts = {
            row[0]
            for row in conn.execute("""
                SELECT amount_kop
                FROM orders
                WHERE status = 'pending'
                  AND created_at > NOW() - INTERVAL '24 hours'
            """).fetchall()
        }

        base_kop = int(base_price) * 100
        available = [
            base_kop + cents
            for cents in range(1, 100)
            if base_kop + cents not in used_amounts
        ]

        if not available:
            raise RuntimeError(
                "Не удалось подобрать уникальные копейки. Попробуйте позже."
            )

        amount_kop = secrets.choice(available)

        row = conn.execute("""
            INSERT INTO orders (
                user_id, chat_id, stars, base_price,
                amount_kop, username, product_type,
                product_name, product_details
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            user_id,
            chat_id,
            stars,
            base_price,
            amount_kop,
            username,
            product_type,
            product_name,
            product_details,
        )).fetchone()

        return row[0], amount_kop


def get_user_orders(user_id: int):
    with db_connect() as conn:
        return conn.execute("""
            SELECT id, product_name, amount_kop, status, created_at
            FROM orders
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 10
        """, (user_id,)).fetchall()


def get_order(order_id: int):
    with db_connect() as conn:
        return conn.execute("""
            SELECT id, user_id, chat_id, stars, base_price,
                   amount_kop, username, status, product_type,
                   product_name, product_details
            FROM orders
            WHERE id = %s
        """, (order_id,)).fetchone()


def start_order_completion(order_id: int):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE orders
            SET status = 'processing'
            WHERE id = %s AND status = 'pending'
            RETURNING id, chat_id, user_id
        """, (order_id,)).fetchone()


def set_order_status(order_id: int, status: str):
    with db_connect() as conn:
        conn.execute(
            "UPDATE orders SET status = %s WHERE id = %s",
            (status, order_id),
        )


# ---------------- MENUS AND PAYMENT ----------------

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


def format_amount(amount_kop: int) -> str:
    return f"{amount_kop // 100}.{amount_kop % 100:02d}"


def payment_text(amount_kop=None) -> str:
    card = escape(MONOBANK_CARD) if MONOBANK_CARD else "РЕКВИЗИТЫ НЕ НАСТРОЕНЫ"

    lines = [
        "💳 <b>РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ</b>",
        "",
        "⚫ <b>MONOBANK</b>",
        f"💳 <code>{card}</code>",
    ]

    if amount_kop is None:
        lines.extend([
            "",
            "⚠️ Сначала оформи заказ — бот выдаст персональную сумму с копейками.",
            "Не переводи деньги по случайной сумме.",
        ])
    else:
        amount = format_amount(amount_kop)
        lines.extend([
            "",
            f"💰 <b>К ОПЛАТЕ: {amount} грн</b>",
            "",
            "🚨 <b>ВАЖНО! ПЕРЕВЕДИ ТОЧНО УКАЗАННУЮ СУММУ С КОПЕЙКАМИ!</b>",
            "⚠️ Не округляй сумму и не меняй копейки — они нужны для определения заказа.",
            f"Например, если указано <b>{amount} грн</b>, переведи ровно <b>{amount} грн</b>.",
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
        InlineKeyboardButton(
            "✍️ Указать своё количество",
            callback_data="custom_stars",
        )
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


def order_confirmation_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Подтвердить заказ", callback_data="confirm")],
        [InlineKeyboardButton("❌ Отменить", callback_data="cancel")],
    ])


def admin_order_keyboard(order_id: int):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "✅ Отметить выполненным",
            callback_data=f"done_{order_id}",
        )]
    ])


# ---------------- COMMAND HANDLERS ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    try:
        register_user(user.id, update.effective_chat.id)
    except Exception:
        logging.exception("Не удалось зарегистрировать пользователя")
        await update.message.reply_text(
            "Не удалось подключиться к базе данных. Попробуй позже."
        )
        return

    await update.message.reply_text(
        "Привет! ⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(),
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "Действие отменено.",
        reply_markup=main_menu(),
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("Команда доступна только администраторам.")
        return

    context.user_data["broadcast_mode"] = True
    await update.message.reply_text(
        "📢 Отправь текст рассылки одним сообщением.\n\n"
        "Для отмены напиши /cancelbroadcast."
    )


async def cancel_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("broadcast_mode", None)
    await update.message.reply_text("Рассылка отменена.")


# ---------------- CALLBACK HANDLER ----------------

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    user = update.effective_user

    if data.startswith("done_"):
        if user.id not in ADMIN_IDS:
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
                "Не удалось уведомить покупателя. Заказ оставлен в ожидании."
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
        lines.append("")
        lines.append("✍️ Свое количество — 0.8 грн за звезду, минимум 50 ⭐.")
        await query.message.reply_text("\n".join(lines))

    elif data == "buy":
        await query.message.reply_text(
            "⭐ Выбери количество звёзд:",
            reply_markup=stars_keyboard(),
        )

    elif data == "custom_stars":
        context.user_data.clear()
        context.user_data["step"] = "custom_stars"
        await query.message.reply_text(
            "✍️ Введи количество звёзд (минимум 50).\n"
            "Цена — 0.8 грн за звезду. Например: 125 звёзд = 100 грн."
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
            await query.message.reply_text("Такого количества нет в прайсе.")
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
            await query.message.reply_text("Такого подарка нет в списке.")
            return

        context.user_data.clear()
        context.user_data.update({
            "step": "username",
            "product_type": "gift",
            "stars": gift_stars,
            "price": gift_price,
            "product_name": gift_name,
            "product_details": f"{gift_name} — {gift_stars} ⭐",
        })

        await query.message.reply_text(
            f"Ты выбрал {gift_name} за {gift_price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )

    elif data == "orders":
        try:
            orders = get_user_orders(user.id)
        except Exception:
            logging.exception("Не удалось получить заказы")
            await query.message.reply_text(
                "Не удалось загрузить заказы. Попробуй позже."
            )
            return

        if not orders:
            await query.message.reply_text("У тебя пока нет заказов.")
            return

        lines = ["📦 ТВОИ ПОСЛЕДНИЕ ЗАКАЗЫ", ""]
        for order_id, product_name, amount_kop, status, created_at in orders:
            status_text = {
                "pending": "Ожидает оплаты",
                "processing": "Выполняется",
                "completed": "Выполнен",
            }.get(status, status)
            lines.append(
                f"№{order_id} — {product_name}\n"
                f"Сумма: {format_amount(amount_kop)} грн\n"
                f"Статус: {status_text}\n"
            )

        await query.message.reply_text("\n".join(lines))

    elif data == "payment":
        await query.message.reply_text(
            payment_text(),
            parse_mode="HTML",
        )

    elif data == "confirm":
        required = ("step", "product_type", "stars", "price", "product_name")
        if any(key not in context.user_data for key in required):
            await query.message.reply_text(
                "Не удалось найти данные заказа. Начни оформление заново."
            )
            return

        if context.user_data.get("step") != "confirm":
            await query.message.reply_text(
                "Сначала укажи username получателя."
            )
            return

        try:
            order_id, amount_kop = create_order(
                user_id=user.id,
                chat_id=update.effective_chat.id,
                stars=context.user_data["stars"],
                base_price=context.user_data["price"],
                username=context.user_data["buyer_username"],
                product_type=context.user_data["product_type"],
                product_name=context.user_data["product_name"],
                product_details=context.user_data.get("product_details", ""),
            )
        except Exception:
            logging.exception("Не удалось создать заказ")
            await query.message.reply_text(
                "Не удалось создать заказ. Попробуй ещё раз позже."
            )
            return

        context.user_data.clear()

        await query.message.reply_text(
            f"✅ Заказ №{order_id} создан!\n\n"
            f"{payment_text(amount_kop)}",
            parse_mode="HTML",
        )

        order = get_order(order_id)
        admin_text = (
            f"🛒 <b>НОВЫЙ ЗАКАЗ №{order_id}</b>\n\n"
            f"Покупатель: <code>{user.id}</code>\n"
            f"Username получателя: {escape(order[6])}\n"
            f"Товар: {escape(order[9])}\n"
            f"Детали: {escape(order[10] or '')}\n"
            f"Сумма: <b>{format_amount(amount_kop)} грн</b>"
        )

        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=admin_text,
                    parse_mode="HTML",
                    reply_markup=admin_order_keyboard(order_id),
                )
            except Exception:
                logging.exception(
                    "Не удалось отправить уведомление администратору %s",
                    admin_id,
                )

    elif data == "cancel":
        context.user_data.clear()
        await query.message.reply_text(
            "Заказ отменён.",
            reply_markup=main_menu(),
        )


# ---------------- TEXT AND BROADCAST ----------------

async def get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user = update.effective_user

    if context.user_data.get("broadcast_mode"):
        if user.id not in ADMIN_IDS:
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
                "❌ Минимальное количество — 50 звёзд. Введи число ещё раз."
            )
            return

        if custom_stars > 100000:
            await message.reply_text(
                "❌ Максимальное количество — 100000 звёзд."
            )
            return

        custom_price = round(custom_stars * 0.8)

        context.user_data.update({
            "step": "username",
            "product_type": "stars",
            "stars": custom_stars,
            "price": custom_price,
            "product_name": f"{custom_stars} ⭐",
            "product_details": (
                f"{custom_stars} ⭐ (свой заказ, 0.8 грн/звезда)"
            ),
        })

        await message.reply_text(
            f"Ты выбрал {custom_stars} ⭐ за {custom_price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
        )
        return

    if context.user_data.get("step") != "username":
        return

    username = (message.text or "").strip()

    if not re.fullmatch(r"@?[A-Za-z0-9_]{5,32}", username):
        await message.reply_text("❌ Неверный username. Попробуй ещё раз.")
        return

    if not username.startswith("@"):
        username = "@" + username

    context.user_data["buyer_username"] = username
    context.user_data["step"] = "confirm"

    await message.reply_text(
        f"Проверь заказ:\n\n"
        f"Товар: {context.user_data['product_name']}\n"
        f"Username: {username}\n"
        f"Цена без копеек: {context.user_data['price']} грн\n\n"
        "Подтверди заказ:",
        reply_markup=order_confirmation_keyboard(),
    )


# ---------------- ERROR HANDLER ----------------

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):
    logging.exception(
        "Ошибка во время обработки обновления",
        exc_info=context.error,
    )


# ---------------- MAIN ----------------

def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в Variables")
    if not DATABASE_URL:
        raise RuntimeError("Не задан DATABASE_URL в Variables")
    if not ADMIN_IDS:
        raise RuntimeError("Не задан ADMIN_IDS или ADMIN_CHAT_ID")

    init_db()

    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(
        CommandHandler("cancelbroadcast", cancel_broadcast)
    )

    application.add_handler(CallbackQueryHandler(buttons))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, get_text)
    )

    application.add_error_handler(error_handler)

    logging.info("TYRE229 STARS bot started")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
