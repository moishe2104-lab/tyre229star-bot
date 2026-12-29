import os
import re
import asyncio
import logging
import secrets
from html import escape
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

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

# Канал, на который нужна подписка перед оформлением заказа.
REQUIRED_CHANNEL = "@TYRE229STARS"
REQUIRED_CHANNEL_URL = "https://t.me/TYRE229STARS"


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
    ("🧸 Мишка", 13, 12),
    ("🌹 Роза", 21, 21),
    ("🚀 Ракета", 43, 39),
    ("🏆 Кубок", 85, 70),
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
            CREATE TABLE IF NOT EXISTS bot_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL
            )
        """)

        conn.execute("""
            INSERT INTO bot_settings (setting_key, setting_value)
            VALUES ('sales_paused', 'false')
            ON CONFLICT (setting_key) DO NOTHING
        """)

        conn.execute("""
            INSERT INTO bot_settings (setting_key, setting_value)
            VALUES ('manual_open_until', '')
            ON CONFLICT (setting_key) DO NOTHING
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


def sales_paused():
    """Проверяет сохранённое в PostgreSQL состояние ручной паузы продаж."""
    with db_connect() as conn:
        row = conn.execute("""
            SELECT setting_value
            FROM bot_settings
            WHERE setting_key = 'sales_paused'
        """).fetchone()
    return bool(row and row[0].lower() == 'true')


def set_sales_paused(paused: bool):
    """Сохраняет состояние ручной паузы; оно переживает перезапуск."""
    value = 'true' if paused else 'false'
    with db_connect() as conn:
        conn.execute("""
            INSERT INTO bot_settings (setting_key, setting_value)
            VALUES ('sales_paused', %s)
            ON CONFLICT (setting_key)
            DO UPDATE SET setting_value = EXCLUDED.setting_value
        """, (value,))


def get_setting(setting_key: str, default: str = '') -> str:
    with db_connect() as conn:
        row = conn.execute(
            "SELECT setting_value FROM bot_settings WHERE setting_key = %s",
            (setting_key,),
        ).fetchone()
    return str(row[0]) if row else default


def set_manual_open_until(until: datetime | None):
    """Устанавливает ручное открытие до ближайшего штатного открытия."""
    value = until.isoformat() if until else ''
    with db_connect() as conn:
        conn.execute("""
            INSERT INTO bot_settings (setting_key, setting_value)
            VALUES ('manual_open_until', %s)
            ON CONFLICT (setting_key)
            DO UPDATE SET setting_value = EXCLUDED.setting_value
        """, (value,))


def manual_open_active() -> bool:
    raw_value = get_setting('manual_open_until', '')
    if not raw_value:
        return False
    try:
        until = datetime.fromisoformat(raw_value)
        if until.tzinfo is None:
            until = until.replace(tzinfo=ZoneInfo('Europe/Kyiv'))
        return datetime.now(ZoneInfo('Europe/Kyiv')) < until
    except (TypeError, ValueError):
        logging.exception('Некорректное значение manual_open_until')
        return False


def is_within_schedule(now: datetime | None = None) -> bool:
    now = now or datetime.now(ZoneInfo('Europe/Kyiv'))
    current_time = now.timetz().replace(tzinfo=None)
    return time(9, 30) <= current_time < time(23, 30)


def next_opening_datetime() -> datetime:
    """Ближайшее открытие по графику 09:30 Europe/Kyiv."""
    now = datetime.now(ZoneInfo('Europe/Kyiv'))
    opening = now.replace(hour=9, minute=30, second=0, microsecond=0)
    if now >= opening:
        opening += timedelta(days=1)
    return opening


def open_manually_until_morning():
    """Открывает магазин вручную до ближайшего штатного открытия."""
    set_sales_paused(False)
    set_manual_open_until(next_opening_datetime())


def store_is_open() -> bool:
    if sales_paused():
        return False
    return is_within_schedule() or manual_open_active()


def next_opening_label() -> str:
    return next_opening_datetime().strftime('%d.%m.%Y в %H:%M')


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

def working_status():
    """Статус магазина с учётом графика и ручного открытия."""
    if sales_paused():
        return "⏸ Продажи временно приостановлены администратором"

    if is_within_schedule():
        return "🟢 Магазин открыт"

    if manual_open_active():
        return "🟢 Магазин открыт администратором вручную"

    return "🔴 Магазин закрыт"


def main_menu(is_admin=False):
    keyboard = [
        [InlineKeyboardButton("⭐ Купить звёзды", callback_data="buy")],
        [InlineKeyboardButton("🎁 Купить подарки", callback_data="gifts")],
        [InlineKeyboardButton("💸 Купить Telegram Premium", callback_data="premium")],
        [InlineKeyboardButton("💰 Прайс", callback_data="price")],
        [InlineKeyboardButton("💳 Реквизиты банков", callback_data="payment")],
        [InlineKeyboardButton("💬 Поддержка", url="https://t.me/TYRE229")],
        [InlineKeyboardButton("⭐ Отзывы", url="https://t.me/OTZYVYTYRE229")],
    ]

    if is_admin:
        if sales_paused():
            keyboard.append([
                InlineKeyboardButton(
                    "▶️ Возобновить продажи",
                    callback_data="resume_sales",
                )
            ])
        else:
            keyboard.append([
                InlineKeyboardButton(
                    "⏸ Приостановить продажи",
                    callback_data="pause_sales",
                )
            ])

        # Дополнительное ручное открытие показывается только вне графика.
        if not is_within_schedule():
            if manual_open_active():
                keyboard.append([
                    InlineKeyboardButton(
                        "🔴 Закрыть магазин вручную",
                        callback_data="close_manual",
                    )
                ])
            elif not sales_paused():
                keyboard.append([
                    InlineKeyboardButton(
                        "🌙 Открыть магазин вручную",
                        callback_data="open_manual",
                    )
                ])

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


def payment_text(
    amount_kop=None,
    product_type="stars",
    delayed=False,
    opening_label=None,
):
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

        if product_type == "stars":
            delivery_text = (
                "⭐ После начала обработки звёздочки поступят в течение 5 минут."
            )
        else:
            delivery_text = (
                "⭐ После начала обработки ожидайте выполнения заказа в течение 5 минут."
            )

        lines.extend([
            "",
            f"💰 <b>К ОПЛАТЕ: {amount} грн</b>",
            "",
            "🚨 <b>ВАЖНО! ПЕРЕВОДИ ТОЧНО УКАЗАННУЮ СУММУ, ВКЛЮЧАЯ КОПЕЙКИ. НЕ ОКРУГЛЯЙ ЕЁ!</b>",
            "",
            "⚠️ <b>ИНАЧЕ ПЛАТЁЖ МОЖЕТ НЕ ИДЕНТИФИЦИРОВАТЬСЯ, И ЗАКАЗ НЕ БУДЕТ ВЫПОЛНЕН.</b>",
        ])

        if delayed:
            lines.extend([
                "",
                "🌙 <b>МАГАЗИН СЕЙЧАС ЗАКРЫТ</b>",
                (
                    "Заказ будет обработан после открытия: "
                    f"{escape(opening_label or '09:30 по Киеву')}."
                ),
            ])

        lines.extend(["", delivery_text])

    return "\n".join(lines)


# ================== КОМАНДЫ ==================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    save_user(
        update.effective_user.id,
        update.effective_chat.id,
    )

    await update.message.reply_text(
        "⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Здесь доступны Telegram Stars, подарки и Telegram Premium.\n\n"
        "🕒 Время работы: 09:30–23:30 (по Киеву)\n"
        f"{working_status()}\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(
            is_admin=update.effective_user.id in ADMIN_IDS
        ),
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


async def stop_broadcasts(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    unsubscribe_user(update.effective_user.id)

    await update.message.reply_text(
        "Ты отписался от рассылок. Чтобы снова подписаться, нажми /start."
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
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


# ================== ПРОВЕРКА ПОДПИСКИ НА КАНАЛ ==================

def subscription_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📢 Подписаться на канал",
                url=REQUIRED_CHANNEL_URL,
            )
        ],
        [
            InlineKeyboardButton(
                "✅ Я подписался — проверить",
                callback_data="check_subscription",
            )
        ],
    ])


async def is_channel_subscribed(bot, user_id: int) -> bool:
    """Проверяет подписку на канал; бот должен быть администратором канала."""
    member = await bot.get_chat_member(
        chat_id=REQUIRED_CHANNEL,
        user_id=user_id,
    )

    if member.status in ("creator", "administrator", "member"):
        return True

    if member.status == "restricted":
        return bool(getattr(member, "is_member", False))

    return False


# ================== ОБРАБОТКА КНОПОК ==================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    user = update.effective_user

    # ---------- РУЧНОЕ УПРАВЛЕНИЕ ПРОДАЖАМИ ----------

    if data in {
        "pause_sales",
        "resume_sales",
        "open_manual",
        "close_manual",
    }:
        if user.id not in ADMIN_IDS:
            await query.answer(
                "Эта кнопка доступна только администратору.",
                show_alert=True,
            )
            return

        try:
            if data == "pause_sales":
                set_sales_paused(True)
                set_manual_open_until(None)
                result_text = "Продажи приостановлены."

            elif data == "resume_sales":
                set_sales_paused(False)
                result_text = "Ручная пауза снята."

            elif data == "open_manual":
                if is_within_schedule():
                    result_text = "Сейчас магазин уже работает по графику."
                else:
                    open_manually_until_morning()
                    result_text = (
                        "Магазин открыт вручную до "
                        f"{next_opening_label()}."
                    )

            else:
                set_manual_open_until(None)
                result_text = "Ручное открытие отключено."

        except Exception:
            logging.exception("Не удалось изменить режим работы магазина")

            await query.answer(
                "Не удалось сохранить режим. Проверь подключение к базе данных.",
                show_alert=True,
            )
            return

        await query.answer(result_text)

        await query.message.reply_text(
            f"{result_text}\n\n{working_status()}",
            reply_markup=main_menu(is_admin=True),
        )
        return

    # ---------- ОТМЕНА ЗАКАЗА АДМИНИСТРАТОРОМ ----------

    if data.startswith("cancelorder_"):
        if user.id not in ADMIN_IDS:
            await query.answer(
                "Только администратор может отменить заказ.",
                show_alert=True,
            )
            return

        try:
            order_id = int(data.split("_", 1)[1])
        except ValueError:
            await query.answer("Неверный номер заказа.")
            return

        await query.answer()

        context.user_data["admin_cancel_order_id"] = order_id
        context.user_data["admin_order_message_id"] = query.message.message_id
        context.user_data["admin_order_chat_id"] = query.message.chat_id

        await query.message.reply_text(
            f"🚫 Отмена заказа №{order_id}\n\n"
            "Напиши причину отмены заказа одним сообщением."
        )
        return

    # ---------- ЗАКАЗ НЕ ВЫПОЛНЕН ----------

    if data.startswith("notdone_"):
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

        set_order_status(order_id, "not_completed")

        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass

        await query.message.reply_text(
            f"❌ Заказ №{order_id} отмечен как невыполненный."
        )
        return

    # ---------- ЗАКАЗ ВЫПОЛНЕН ----------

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
                "Этот заказ уже обработан или не найден."
            )
            return

        _, buyer_chat_id, _ = order

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    "✅ Ваш заказ выполнен!\n\n"
                    "Спасибо, что воспользовались TYRE229 STARS! ⭐\n\n"
                    "Будем благодарны за ваш отзыв! ❤️\n"
                    "Оставить отзыв можно в личных сообщениях: @TYRE229."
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

    # ---------- ПРОВЕРКА ПОДПИСКИ ----------

    if data == "check_subscription":
        try:
            subscribed = await is_channel_subscribed(
                context.bot,
                user.id,
            )
        except Exception:
            logging.exception("Не удалось проверить подписку на канал")

            await query.answer(
                "Не удалось проверить подписку. Попробуй позже. Если ошибка повторяется, проверь, что бот добавлен администратором канала.",
                show_alert=True,
            )
            return

        if not subscribed:
            await query.answer(
                "Подписка пока не найдена. Подпишись на канал и нажми проверить ещё раз.",
                show_alert=True,
            )
            return

        data = context.user_data.pop(
            "pending_subscription_action",
            "buy",
        )

    # ---------- ОСТАЛЬНЫЕ КНОПКИ ----------

    purchase_action = (
        data in {
            "buy",
            "gifts",
            "premium",
            "custom_stars",
            "confirm",
        }
        or data.startswith("stars_")
        or data.startswith("gift_")
        or data.startswith("premium_")
    )

    if purchase_action:
        try:
            subscribed = await is_channel_subscribed(
                context.bot,
                user.id,
            )
        except Exception:
            logging.exception("Ошибка проверки подписки на канал")

            await query.answer(
                "Не удалось проверить подписку. Попробуй позже.",
                show_alert=True,
            )
            return

        if not subscribed:
            context.user_data["pending_subscription_action"] = data

            await query.answer()

            await query.message.reply_text(
                "📢 <b>Подпишись на наш канал!</b>\n\n"
                "Чтобы оформить заказ в TYRE229 STARS, необходимо подписаться на @TYRE229STARS.\n"
                "После подписки нажми кнопку проверки.",
                parse_mode="HTML",
                reply_markup=subscription_keyboard(),
            )
            return

    if purchase_action and sales_paused():
        await query.answer(
            "Продажи временно приостановлены. Попробуй позже.",
            show_alert=True,
        )
        return

    await query.answer()

    if data == "back":
        context.user_data.clear()

        await query.message.reply_text(
            "Выбери нужный раздел:",
            reply_markup=main_menu(is_admin=user.id in ADMIN_IDS),
        )

    elif data == "price":
        lines = [
            "⭐ <b>ПРАЙС TYRE229 STARS</b>",
            "",
            "⭐ <b>ЗВЁЗДЫ:</b>",
        ]

        for stars, price in PRICES.items():
            lines.append(f"{stars} ⭐ — {price} грн")

        lines.extend([
            "",
            "🎁 <b>ПОДАРКИ:</b>",
            "🧸 Мишка — 13 ⭐ / 12 грн",
            "🌹 Роза — 21 ⭐ / 21 грн",
            "🚀 Ракета — 43 ⭐ / 39 грн",
            "🏆 Кубок — 85 ⭐ / 70 грн",
            "",
            "💎 <b>TELEGRAM PREMIUM:</b>",
            "3 месяца — 540 грн",
            "6 месяцев — 720 грн",
            "1 год — 1300 грн",
        ])

        await query.message.reply_text(
            "\n".join(lines),
            parse_mode="HTML",
        )

    elif data == "buy":
        await query.message.reply_text(
            "⭐ Выбери количество звёзд:",
            reply_markup=stars_keyboard(),
        )

    elif data == "custom_stars":
        context.user_data.clear()
        context.user_data["step"] = "custom_stars"

        await query.message.reply_text(
            "✍️ Введи количество звёзд (минимум 50).\n\n"
            "💰 Цена — 0,80 грн за 1 звезду."
        )

    elif data == "gifts":
        await query.message.reply_text(
            "🎁 Выбери подарок:",
            reply_markup=gifts_keyboard(),
        )

    elif data == "premium":
        await query.message.reply_text(
            "🎁 Выбери срок Telegram Premium:",
            reply_markup=premium_keyboard(),
        )

    elif data.startswith("premium_"):
        try:
            months = int(data.split("_", 1)[1])
        except ValueError:
            return

        if months not in PREMIUM:
            await query.message.reply_text(
                "Такого варианта Premium нет."
            )
            return

        price = PREMIUM[months]

        if months == 12:
            product_name = "Telegram Premium — 1 год"
        else:
            product_name = f"Telegram Premium — {months} месяцев"

        context.user_data.clear()
        context.user_data.update({
            "step": "username",
            "product_type": "premium",
            "stars": 0,
            "price": price,
            "product_name": product_name,
            "product_details": product_name,
        })

        await query.message.reply_text(
            f"💎 Ты выбрал {product_name} за {price} грн.\n\n"
            "Теперь отправь Telegram username получателя.\n"
            "Например: @username"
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
            logging.exception("Не удалось сохранить заказ")

            await query.message.reply_text(
                "Не удалось оформить заказ из-за ошибки базы данных. "
                "Попробуй позже."
            )
            return

        delayed_order = not store_is_open()
        opening_label = next_opening_label() if delayed_order else None

        recipient_label = "👤 Получатель"

        delay_note = (
            f"\n🌙 Магазин закрыт. Заказ ожидает открытия: {opening_label}.\n"
            if delayed_order
            else ""
        )

        admin_text = (
            "🛒 НОВЫЙ ЗАКАЗ TYRE229 STARS!\n\n"
            f"🧾 Заказ №{order_id}\n"
            f"Товар: {product_name}\n"
            f"Детали: {product_details}\n"
            f"💰 Базовая цена: {price} грн\n"
            f"💳 К оплате: {format_amount(amount_kop)} грн\n"
            f"{recipient_label}: {username}\n"
            f"🆔 Покупатель: {user.id}\n"
            f"📱 Имя: {user.full_name}\n"
            f"{delay_note}\n"
            "Проверь оплату и выполнение заказа вручную."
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

        buyer_recipient_label = "Получатель"

        await query.message.reply_text(
            f"✅ Заказ №{order_id} оформлен!\n\n"
            f"Товар: {product_name}\n"
            f"{buyer_recipient_label}: <code>{escape(username)}</code>\n\n"
            + payment_text(
                amount_kop,
                product_type,
                delayed=delayed_order,
                opening_label=opening_label,
            ),
            parse_mode="HTML",
        )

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
            "admin_order_message_id",
            None,
        )
        admin_order_chat_id = context.user_data.pop(
            "admin_order_chat_id",
            None,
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

    # ---------- ПРОВЕРКА РУЧНОЙ ПАУЗЫ ----------

    if sales_paused() and context.user_data.get("step") in {
        "custom_stars",
        "username",
        "confirm",
    }:
        await message.reply_text(
            "⏸ Продажи временно приостановлены администратором.\n"
            "Попробуй продолжить оформление позже."
        )
        return

    # ---------- СОБСТВЕННОЕ КОЛИЧЕСТВО ЗВЁЗД ----------

    if context.user_data.get("step") == "custom_stars":
        raw_count = (
            (message.text or "")
            .strip()
            .replace(" ", "")
        )

        if not raw_count.isdigit():
            await message.reply_text(
                "❌ Введи количество звёзд целым числом."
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
                f"{custom_stars} ⭐ (своё количество)"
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
        reply_markup=main_menu(
            is_admin=update.effective_user.id in ADMIN_IDS
        ),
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
