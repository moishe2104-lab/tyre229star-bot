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
            CREATE TABLE IF NOT EXISTS account_products (
                id BIGSERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price INTEGER NOT NULL CHECK (price > 0),
                stock INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0),
                active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
            ALTER TABLE orders
            ADD COLUMN IF NOT EXISTS account_product_id BIGINT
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
    with db_connect() as conn:
        row = conn.execute("""
            SELECT setting_value
            FROM bot_settings
            WHERE setting_key = 'sales_paused'
        """).fetchone()

    return bool(row and row[0].lower() == 'true')


def set_sales_paused(paused: bool):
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
    now = datetime.now(ZoneInfo('Europe/Kyiv'))

    opening = now.replace(
        hour=9,
        minute=30,
        second=0,
        microsecond=0,
    )

    if now >= opening:
        opening += timedelta(days=1)

    return opening


def open_manually_until_morning():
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
    account_product_id=None,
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
                user_id,
                chat_id,
                stars,
                base_price,
                amount_kop,
                username,
                status,
                product_type,
                product_name,
                product_details,
                account_product_id
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                'pending', %s, %s, %s, %s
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
            account_product_id,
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


def get_order_for_admin_message(order_id):
    with db_connect() as conn:
        return conn.execute("""
            SELECT chat_id, product_type, product_name, status
            FROM orders
            WHERE id = %s
        """, (order_id,)).fetchone()


def admin_message_keyboard(order_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "📨 Написать покупателю",
            callback_data=f"adminmsg_{order_id}",
        )
    ]])


def cancel_order_db(order_id):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE orders
            SET status = 'cancelled'
            WHERE id = %s
              AND status IN ('pending', 'processing')
            RETURNING chat_id
        """, (order_id,)).fetchone()


# ================== КАТАЛОГ АККАУНТОВ ==================

def get_account_products(available_only=True):
    with db_connect() as conn:
        if available_only:
            return conn.execute("""
                SELECT id, title, description, price, stock
                FROM account_products
                WHERE active = TRUE AND stock > 0
                ORDER BY id DESC
            """).fetchall()

        return conn.execute("""
            SELECT id, title, description, price, stock, active
            FROM account_products
            ORDER BY id DESC
        """).fetchall()


def get_account_product(product_id):
    with db_connect() as conn:
        return conn.execute("""
            SELECT id, title, description, price, stock, active
            FROM account_products
            WHERE id = %s
        """, (product_id,)).fetchone()


def add_account_product(title, description, price, stock):
    with db_connect() as conn:
        row = conn.execute("""
            INSERT INTO account_products (title, description, price, stock)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (title, description, price, stock)).fetchone()

        return int(row[0])


def update_account_stock(product_id, stock):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE account_products
            SET stock = %s
            WHERE id = %s
            RETURNING id
        """, (stock, product_id)).fetchone()


def set_account_product_active(product_id, active):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE account_products
            SET active = %s
            WHERE id = %s
            RETURNING id
        """, (active, product_id)).fetchone()


def confirm_account_payment(order_id):
    with db_connect() as conn:
        order = conn.execute("""
            SELECT chat_id, account_product_id, product_name
            FROM orders
            WHERE id = %s AND product_type = 'account' AND status = 'pending'
            FOR UPDATE
        """, (order_id,)).fetchone()

        if not order:
            return None, 'not_pending'

        buyer_chat_id, product_id, product_name = order

        if product_id is None:
            return None, 'missing_product'

        updated = conn.execute("""
            UPDATE account_products
            SET stock = stock - 1
            WHERE id = %s AND active = TRUE AND stock > 0
            RETURNING stock
        """, (product_id,)).fetchone()

        if not updated:
            return None, 'out_of_stock'

        conn.execute("""
            UPDATE orders
            SET status = 'paid'
            WHERE id = %s
        """, (order_id,))

        return {
            'chat_id': buyer_chat_id,
            'product_name': product_name,
            'stock_left': int(updated[0]),
        }, 'ok'


def complete_account_order(order_id):
    with db_connect() as conn:
        return conn.execute("""
            UPDATE orders
            SET status = 'completed'
            WHERE id = %s
              AND product_type = 'account'
              AND status = 'paid'
            RETURNING chat_id, product_name
        """, (order_id,)).fetchone()


# ================== КЛАВИАТУРЫ ==================

def working_status():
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
        [InlineKeyboardButton("👤 Telegram-аккаунты", callback_data="accounts")],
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

        keyboard.extend([
            [
                InlineKeyboardButton(
                    "➕ Добавить аккаунт",
                    callback_data="account_admin_add",
                )
            ],
            [
                InlineKeyboardButton(
                    "📋 Управление аккаунтами",
                    callback_data="account_admin_list",
                )
            ],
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


def account_products_keyboard(products):
    keyboard = []

    for product_id, title, description, price, stock in products:
        short_title = title[:35]

        keyboard.append([
            InlineKeyboardButton(
                f"{short_title} — {price} грн (в наличии: {stock})",
                callback_data=f"account_view_{product_id}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton("⬅️ Назад", callback_data="back")
    ])

    return InlineKeyboardMarkup(keyboard)


def account_detail_keyboard(product_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🛒 Оформить заявку",
                callback_data=f"account_buy_{product_id}",
            )
        ],
        [
            InlineKeyboardButton(
                "⬅️ К каталогу",
                callback_data="accounts",
            )
        ],
    ])


def account_confirm_keyboard(product_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Подтвердить заказ",
                callback_data=f"account_confirm_{product_id}",
            )
        ],
        [
            InlineKeyboardButton(
                "❌ Отмена",
                callback_data="accounts",
            )
        ],
    ])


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
    member = await bot.get_chat_member(
        chat_id=REQUIRED_CHANNEL,
        user_id=user_id,
    )

    if member.status in ("creator", "administrator", "member"):
        return True

    if member.status == "restricted":
        return bool(getattr(member, "is_member", False))

    return False


# ================== КОМАНДЫ УПРАВЛЕНИЯ КАТАЛОГОМ ==================

async def add_account_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    context.user_data["account_add_step"] = "title"
    context.user_data.pop("account_add_data", None)

    await update.message.reply_text(
        "Введи название позиции каталога (до 100 символов)."
    )


async def list_accounts_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    rows = get_account_products(available_only=False)

    if not rows:
        await update.message.reply_text(
            "Каталог пока пуст. Добавить позицию: /addaccount"
        )
        return

    lines = ["📋 <b>КАТАЛОГ АККАУНТОВ</b>", ""]

    for product_id, title, description, price, stock, active in rows:
        state = "🟢 активен" if active else "⚪ скрыт"

        lines.append(
            f"<b>#{product_id} — {escape(title)}</b>\n"
            f"Цена: {price} грн | Остаток: {stock} | {state}\n"
            f"{escape(description[:250])}\n"
        )

    lines.extend([
        "Управление остатком: <code>/accountstock ID КОЛИЧЕСТВО</code>",
        "Скрыть: <code>/hideaccount ID</code>",
        "Показать: <code>/showaccount ID</code>",
        "Добавить: <code>/addaccount</code>",
    ])

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
    )


async def account_stock_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    if len(context.args) != 2 or not all(x.isdigit() for x in context.args):
        await update.message.reply_text(
            "Формат: /accountstock ID КОЛИЧЕСТВО"
        )
        return

    product_id, stock = map(int, context.args)

    if stock > 100000:
        await update.message.reply_text(
            "Максимальный остаток — 100000."
        )
        return

    row = update_account_stock(product_id, stock)

    await update.message.reply_text(
        "✅ Остаток обновлён." if row else "Позиция не найдена."
    )


async def hide_account_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text(
            "Формат: /hideaccount ID"
        )
        return

    row = set_account_product_active(int(context.args[0]), False)

    await update.message.reply_text(
        "✅ Позиция скрыта." if row else "Позиция не найдена."
    )


async def show_account_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text(
            "Формат: /showaccount ID"
        )
        return

    row = set_account_product_active(int(context.args[0]), True)

    await update.message.reply_text(
        "✅ Позиция включена." if row else "Позиция не найдена."
    )


async def cancel_add_account_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        return

    context.user_data.pop("account_add_step", None)
    context.user_data.pop("account_add_data", None)

    await update.message.reply_text("Добавление позиции отменено.")


# ================== ОБРАБОТКА КНОПОК ==================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    user = update.effective_user

    # ---------- ГОТОВЫЕ СООБЩЕНИЯ ПОКУПАТЕЛЮ ----------

    if data.startswith("adminmsg_") or data.startswith("adminmsgsend_"):
        if user.id not in ADMIN_IDS:
            await query.answer("Доступно только администратору.", show_alert=True)
            return

        if data.startswith("adminmsgsend_"):
            parts = data.split("_")
            try:
                order_id = int(parts[1])
                template_id = parts[2]
            except (ValueError, IndexError):
                await query.answer("Некорректная команда.", show_alert=True)
                return

            templates = {
                "payment": "✅ Оплата по вашему заказу подтверждена. Спасибо!",
                "work": "⏳ Ваш заказ принят в обработку. Пожалуйста, ожидайте.",
                "ready": "📦 Ваш заказ готов. По вопросам получения обратитесь в поддержку @TYRE229.",
                "help": "ℹ️ По вашему заказу есть обновление. Если нужна помощь, напишите в поддержку @TYRE229.",
            }
            text_to_send = templates.get(template_id)
            if not text_to_send:
                await query.answer("Неизвестный шаблон.", show_alert=True)
                return

            order = get_order_for_admin_message(order_id)
            if not order:
                await query.answer("Заказ не найден.", show_alert=True)
                return

            try:
                await context.bot.send_message(chat_id=order[0], text=text_to_send)
            except Exception:
                logging.exception("Не удалось отправить уведомление покупателю")
                await query.answer("Не удалось отправить сообщение.", show_alert=True)
                return

            await query.answer("Сообщение отправлено покупателю.")
            await query.message.reply_text(
                f"📨 Уведомление отправлено по заказу №{order_id}. "
                "Можно отправить ещё одно через кнопку в карточке заказа."
            )
            return

        try:
            order_id = int(data.split("_", 1)[1])
        except ValueError:
            await query.answer("Неверный номер заказа.", show_alert=True)
            return

        order = get_order_for_admin_message(order_id)
        if not order:
            await query.answer("Заказ не найден.", show_alert=True)
            return

        await query.answer()
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✍️ Написать своё сообщение", callback_data=f"adminmsgcustom_{order_id}")],
            [InlineKeyboardButton("✅ Оплата подтверждена", callback_data=f"adminmsgsend_{order_id}_payment")],
            [InlineKeyboardButton("⏳ Заказ в обработке", callback_data=f"adminmsgsend_{order_id}_work")],
            [InlineKeyboardButton("📦 Заказ готов", callback_data=f"adminmsgsend_{order_id}_ready")],
            [InlineKeyboardButton("ℹ️ Обновление по заказу", callback_data=f"adminmsgsend_{order_id}_help")],
            [InlineKeyboardButton("↩️ Назад к заказу", callback_data="adminmsgback")],
        ])
        await query.message.reply_text(
            f"📨 Сообщение покупателю по заказу №{order_id}\n"
            f"Товар: {order[2]}\n\nВыбери готовое уведомление:",
            reply_markup=keyboard,
        )
        return

    if data == "adminmsgback":
        await query.answer("Открой кнопку сообщений в карточке заказа ещё раз.")
        return

    # ---------- АДМИНСКИЙ КАТАЛОГ АККАУНТОВ ----------

    if data in {"account_admin_add", "account_admin_list"}:
        if user.id not in ADMIN_IDS:
            await query.answer(
                "Доступно только администратору.",
                show_alert=True,
            )
            return

        await query.answer()

        if data == "account_admin_add":
            context.user_data["account_add_step"] = "title"
            context.user_data.pop("account_add_data", None)

            await query.message.reply_text(
                "Введи название позиции каталога (до 100 символов).\n"
                "Для отмены: /canceladdaccount"
            )

        else:
            rows = get_account_products(available_only=False)

            if not rows:
                await query.message.reply_text(
                    "Каталог пуст. Добавить: /addaccount"
                )
                return

            lines = ["📋 <b>КАТАЛОГ АККАУНТОВ</b>", ""]

            for product_id, title, description, price, stock, active in rows:
                state = "🟢 активен" if active else "⚪ скрыт"

                lines.append(
                    f"<b>#{product_id} — {escape(title)}</b>\n"
                    f"Цена: {price} грн | Остаток: {stock} | {state}\n"
                    f"{escape(description[:200])}\n"
                )

            lines.extend([
                "Остаток: /accountstock ID КОЛИЧЕСТВО",
                "Скрыть: /hideaccount ID",
                "Показать: /showaccount ID",
            ])

            await query.message.reply_text(
                "\n".join(lines),
                parse_mode="HTML",
            )

        return

    # ---------- РУЧНОЕ ПОДТВЕРЖДЕНИЕ ОПЛАТЫ АККАУНТА ----------

    if data.startswith("account_paid_"):
        if user.id not in ADMIN_IDS:
            await query.answer(
                "Только администратор может подтвердить оплату.",
                show_alert=True,
            )
            return

        try:
            order_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            await query.answer("Неверный номер заказа.")
            return

        try:
            result, status = confirm_account_payment(order_id)

        except Exception:
            logging.exception(
                "Не удалось подтвердить оплату аккаунта"
            )
            await query.answer(
                "Ошибка базы данных.",
                show_alert=True,
            )
            return

        if status == "not_pending":
            await query.answer(
                "Заказ уже обработан или не найден.",
                show_alert=True,
            )
            return

        if status == "out_of_stock":
            await query.answer(
                "Товар уже закончился. Не подтверждай оплату.",
                show_alert=True,
            )
            return

        if status != "ok":
            await query.answer(
                "Не удалось подтвердить заказ.",
                show_alert=True,
            )
            return

        await query.answer("Оплата подтверждена.")

        try:
            await context.bot.send_message(
                chat_id=result["chat_id"],
                text=(
                    f"✅ Оплата за позицию «{result['product_name']}» подтверждена.\n\n"
                    "Администратор подготовит выдачу и свяжется с тобой через поддержку @TYRE229.\n"
                    "Не отправляй никому коды входа, пароли или коды восстановления."
                ),
            )
        except Exception:
            logging.exception(
                "Не удалось уведомить покупателя об оплате"
            )

        try:
            await query.edit_message_text(
                query.message.text
                + f"\n\n✅ ОПЛАТА ПОДТВЕРЖДЕНА. Остаток: {result['stock_left']}",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(
                        "📦 Отметить выдачу",
                        callback_data=f"account_delivered_{order_id}",
                    )],
                    [InlineKeyboardButton(
                        "📨 Написать покупателю",
                        callback_data=f"adminmsg_{order_id}",
                    )],
                ]),
            )
        except Exception:
            logging.exception(
                "Не удалось обновить карточку заказа"
            )        except Exception:
            logging.exception(
                "Не удалось уведомить покупателя об оплате"
            )

        try:
            await query.edit_message_text(
                query.message.text
                + f"\n\n✅ ОПЛАТА ПОДТВЕРЖДЕНА. Остаток: {result['stock_left']}",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(
                        "📦 Отметить выдачу",
                        callback_data=f"account_delivered_{order_id}",
                    )],
                    [InlineKeyboardButton(
                        "📨 Написать покупателю",
                        callback_data=f"adminmsg_{order_id}",
                    )],
                ]),
            )
        except Exception:
            logging.exception(
                "Не удалось обновить карточку заказа"
            )

        return

    # ---------- РУЧНАЯ ОТМЕТКА ВЫДАЧИ АККАУНТА ----------

    if data.startswith("account_delivered_"):
        if user.id not in ADMIN_IDS:
            await query.answer(
                "Только администратор может отметить выдачу.",
                show_alert=True,
            )
            return

        try:
            order_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            await query.answer("Неверный номер заказа.")
            return

        result = complete_account_order(order_id)

        if not result:
            await query.answer(
                "Заказ не найден или ещё не оплачен.",
                show_alert=True,
            )
            return

        buyer_chat_id, product_name = result

        await query.answer("Выдача отмечена.")

        try:
            await context.bot.send_message(
                chat_id=buyer_chat_id,
                text=(
                    f"📦 Заказ «{product_name}» отмечен администратором как выданный.\n\n"
                    "По вопросам получения товара обратись в поддержку @TYRE229.\n"
                    "Не передавай одноразовые коды входа и пароли."
                ),
            )
        except Exception:
            logging.exception(
                "Не удалось уведомить покупателя о выдаче"
            )

        try:
            await query.edit_message_reply_markup(
                reply_markup=admin_message_keyboard(order_id)
            )
        except Exception:
            pass

        await query.message.reply_text(
            f"✅ Заказ №{order_id} отмечен как выданный."
        )
        return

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
            logging.exception(
                "Не удалось изменить режим работы магазина"
            )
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
            await query.edit_message_reply_markup(
                reply_markup=admin_message_keyboard(order_id)
            )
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
            await query.edit_message_reply_markup(
                reply_markup=admin_message_keyboard(order_id)
            )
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
            logging.exception(
                "Не удалось проверить подписку на канал"
            )
            await query.answer(
                "Не удалось проверить подписку. Попробуй позже. "
                "Если ошибка повторяется, проверь, что бот добавлен администратором канала.",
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
            "accounts",
        }
        or data.startswith("stars_")
        or data.startswith("gift_")
        or data.startswith("premium_")
        or data.startswith("account_view_")
        or data.startswith("account_buy_")
        or data.startswith("account_confirm_")
    )

    if purchase_action:
        try:
            subscribed = await is_channel_subscribed(
                context.bot,
                user.id,
            )

        except Exception:
            logging.exception(
                "Ошибка проверки подписки на канал"
            )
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

    elif data == "accounts":
        rows = get_account_products(available_only=True)

        if not rows:
            await query.message.reply_text(
                "👤 Сейчас нет Telegram-аккаунтов в наличии.\n"
                "Попробуй позже или напиши в поддержку @TYRE229."
            )

        else:
            await query.message.reply_text(
                "👤 <b>КАТАЛОГ TELEGRAM-АККАУНТОВ</b>\n\n"
                "Выбери позицию, чтобы посмотреть описание и наличие.",
                parse_mode="HTML",
                reply_markup=account_products_keyboard(rows),
            )

    elif data.startswith("account_view_"):
        try:
            product_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            return

        product = get_account_product(product_id)

        if not product or not product[5] or product[4] <= 0:
            await query.message.reply_text(
                "Эта позиция уже недоступна."
            )
            return

        _, title, description, price, stock, active = product

        await query.message.reply_text(
            f"👤 <b>{escape(title)}</b>\n\n"
            f"{escape(description)}\n\n"
            f"💰 Цена: <b>{price} грн</b>\n"
            f"📦 В наличии: <b>{stock}</b>\n\n"
            "Для выдачи товара с тобой свяжется поддержка. "
            "Бот не принимает и не пересылает коды входа или пароли.",
            parse_mode="HTML",
            reply_markup=account_detail_keyboard(product_id),
        )

    elif data.startswith("account_buy_"):
        try:
            product_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            return

        product = get_account_product(product_id)

        if not product or not product[5] or product[4] <= 0:
            await query.message.reply_text(
                "Эта позиция уже недоступна."
            )
            return

        _, title, description, price, stock, active = product

        await query.message.reply_text(
            f"📋 <b>ПРОВЕРЬ ЗАЯВКУ</b>\n\n"
            f"Товар: {escape(title)}\n"
            f"Описание: {escape(description)}\n"
            f"Цена: <b>{price} грн</b>\n\n"
            "После подтверждения появятся банковские реквизиты. "
            "Оплату проверит администратор вручную.",
            parse_mode="HTML",
            reply_markup=account_confirm_keyboard(product_id),
        )

    elif data.startswith("account_confirm_"):
        try:
            product_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            return

        product = get_account_product(product_id)
