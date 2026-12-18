
import os
import re
import logging
import random

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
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

MONOBANK_CARD = os.getenv("MONOBANK_CARD", "")
PRIVATBANK_CARD = os.getenv("PRIVATBANK_CARD", "")
PUMB_CARD = os.getenv("PUMB_CARD", "")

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
    ("🧸 Мишка", "13 ⭐", 12),
    ("🌹 Роза", "21 ⭐", 20),
    ("🚀 Ракета", "43 ⭐", 38),
    ("🏆 Кубок", "85 ⭐", 70),
]

ORDERS = {}
RESERVED_KOPECKS = {}
NEXT_ORDER_ID = 1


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

    if amount_kop is not None:
        amount = format_amount(amount_kop)

        lines.extend([
            "",
            f"💰 К ОПЛАТЕ: {amount} грн",
            "",
            "🚨 ВАЖНО! ОПЛАЧИВАЙТЕ ИМЕННО УКАЗАННУЮ СУММУ С КОПЕЙКАМИ!",
            "⚠️ Если отправить сумму без копеек или с другой суммой,",
            "заказ может не получиться идентифицировать.",
            f"Например: {amount} грн — отправляйте ровно {amount} грн.",
            "",
            "После оплаты дождитесь подтверждения администратора.",
        ])
    else:
        lines.extend([
            "",
            "⚠️ Сначала оформите заказ и получите точную сумму с копейками.",
            "Не оплачивайте произвольную сумму.",
        ])

    return "\n".join(lines)


def show_gifts_keyboard():
    keyboard = []

    for index, (name, stars_text, price) in enumerate(GIFTS):
        keyboard.append([
            InlineKeyboardButton(
                f"{name} — {stars_text} — {price} грн",
                callback_data=f"gift_{index}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton("❌ Отмена", callback_data="cancel")
    ])

    return InlineKeyboardMarkup(keyboard)


def show_stars_keyboard():
    keyboard = []
    values = list(PRICES.keys())

    for i in range(0, len(values), 2):
        row = [
            InlineKeyboardButton(
                f"{v} ⭐ — {PRICES[v]} грн",
                callback_data=f"stars_{v}",
            )
            for v in values[i:i + 2]
        ]
        keyboard.append(row)

    keyboard.append([
        InlineKeyboardButton("❌ Отмена", callback_data="cancel")
    ])

    return InlineKeyboardMarkup(keyboard)


def create_order(user_id, chat_id, username, product_name, price, details):
    global NEXT_ORDER_ID

    used = RESERVED_KOPECKS.setdefault(price, set())

    available = [
        kopeck for kopeck in range(1, 100)
        if kopeck not in used
    ]

    if not available:
        raise RuntimeError(
            "Все варианты копеек для этой цены заняты. "
            "Попробуйте позже."
        )

    kopecks = random.choice(available)
    used.add(kopecks)

    amount_kop = price * 100 + kopecks
    order_id = NEXT_ORDER_ID
    NEXT_ORDER_ID += 1

    ORDERS[order_id] = {
        "user_id": user_id,
        "chat_id": chat_id,
        "username": username,
        "product_name": product_name,
        "price": price,
        "amount_kop": amount_kop,
        "details": details,
        "status": "pending",
    }

    return order_id, amount_kop


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    await update.message.reply_text(
        "⭐ Добро пожаловать в TYRE229 STARS!\n\n"
        "Здесь ты можешь купить Telegram Stars и подарки.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_menu(),
    )


async def show_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lines = ["⭐ ПРАЙС TYRE229 STARS", ""]

    for stars, price in PRICES.items():
        lines.append(f"{stars} ⭐ — {price} грн")

    await update.callback_query.message.reply_text(
        "\n".join(lines)
    )


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global RESERVED_KOPECKS

    query = update.callback_query
    data = query.data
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

        order = ORDERS.get(order_id)

        if not order or order["status"] != "pending":
            await query.message.reply_text(
                "Этот заказ уже выполнен или не найден."
            )
            return

        order["status"] = "completed"

        try:
            await context.bot.send_message(
                chat_id=order["chat_id"],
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
            logging.exception(
                "Не удалось отправить покупателю сообщение"
            )

            order["status"] = "pending"
            await query.message.reply_text(
                "Не удалось уведомить покупателя. "
                "Заказ оставлен в ожидании."
            )
            return

        RESERVED_KOPECKS.get(order["price"], set()).discard(
            order["amount_kop"] % 100
        )

        try:
            await query.edit_message_reply_markup(
                reply_markup=None
            )
        except Exception:
            pass

        await query.message.reply_text(
            f"Заказ №{order_id} отмечен выполненным."
        )
        return

    await query.answer()

    if data == "price":
        await show_price(update, context)

    elif data == "buy":
        await query.message.reply_text(
            "⭐ Выбери количество звёзд:",
            reply_markup=show_stars_keyboard(),
        )

    elif data == "gifts":
        await query.message.reply_text(
            "🎁 Выбери подарок:",
            reply_markup=show_gifts_keyboard(),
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
        context.user_data["product_type"] = "stars"
        context.user_data["stars"] = stars
        context.user_data["price"] = PRICES[stars]
        context.user_data["product_name"] = f"{stars} ⭐"
        context.user_data["step"] = "username"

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
        context.user_data["product_type"] = "gift"
        context.user_data["price"] = gift_price
        context.user_data["product_name"] = gift_name
        context.user_data["product_details"] = gift_stars
        context.user_data["step"] = "username"

        await query.message.reply_text(
            f"Ты выбрал {gift_name} ({gift_stars}) "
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
        product_name = context.user_data.get("product_name")
        price = context.user_data.get("price")

        if not username or not product_name or price is None:
            await query.message.reply_text(
                "Начни оформление заказа заново: /start"
            )
            return

        details = context.user_data.get("product_details", "")

        if context.user_data.get("product_type") == "stars":
            details = f"{context.user_data.get('stars')} ⭐"

        try:
            order_id, amount_kop = create_order(
                user_id=user.id,
                chat_id=query.message.chat_id,
                username=username,
                product_name=product_name,
                price=price,
                details=details,
            )
        except RuntimeError as error:
            await query.message.reply_text(str(error))
            return

        admin_text = (
            "🛒 НОВЫЙ ЗАКАЗ TYRE229 STARS!\n\n"
            f"🧾 Заказ №{order_id}\n"
            f"Товар: {product_name}\n"
            f"Детали: {details}\n"
            f"💰 Базовая цена: {price} грн\n"
            f"💳 К оплате: {format_amount(amount_kop)} грн\n"
            f"👤 Получатель: {username}\n"
            f"🆔 Покупатель: {user.id}\n"
            f"📱 Имя: {user.full_name}\n\n"
            "Проверь оплату и выполнение заказа вручную."
        )

        admin_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Заказ выполнен",
                    callback_data=f"done_{order_id}",
                )
            ]
        ])

        await query.message.reply_text(
            f"✅ Заказ №{order_id} оформлен!\n\n"
            f"Товар: {product_name}\n"
            f"Получатель: {username}\n\n"
            + payment_text(amount_kop),
            reply_markup=main_menu(),
        )

        if ADMIN_CHAT_ID:
            try:
                await context.bot.send_message(
                    chat_id=ADMIN_CHAT_ID,
                    text=admin_text,
                    reply_markup=admin_keyboard,
                )
            except Exception:
                logging.exception(
                    "Не удалось отправить заказ администратору"
                )

        context.user_data.clear()

    elif data == "cancel":
        context.user_data.clear()

        await query.message.reply_text(
            "Заказ отменён.",
            reply_markup=main_menu(),
        )

    elif data == "orders":
        user_orders = [
            (order_id, order)
            for order_id, order in ORDERS.items()
            if order["user_id"] == user.id
        ]

        if not user_orders:
            await query.message.reply_text(
                "У тебя пока нет заказов."
            )
        else:
            lines = ["📦 ТВОИ ЗАКАЗЫ", ""]

            for order_id, order in user_orders[-10:]:
                status = (
                    "✅ Выполнен"
                    if order["status"] == "completed"
                    else "⏳ Ожидает выполнения"
                )

                lines.append(
                    f"№{order_id} — {order['product_name']} — "
                    f"{format_amount(order['amount_kop'])} грн — "
                    f"{status}"
                )

            await query.message.reply_text(
                "\n".join(lines)
            )

    elif data == "payment":
        await query.message.reply_text(payment_text())


async def get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("step") != "username":
        return

    username = update.message.text.strip()

    if not re.fullmatch(r"@?[A-Za-z0-9_]{5,32}", username):
        await update.message.reply_text(
            "❌ Неверный username. Попробуй ещё раз."
        )
        return

    if not username.startswith("@"):
        username = "@" + username

    context.user_data["buyer_username"] = username
    context.user_data["step"] = "confirm"

    product_name = context.user_data["product_name"]
    price = context.user_data["price"]
    details = context.user_data.get("product_details", "")

    if context.user_data.get("product_type") == "stars":
        details = f"{context.user_data.get('stars')} ⭐"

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

    await update.message.reply_text(
        "📋 ПРОВЕРЬ ЗАКАЗ:\n\n"
        f"Товар: {product_name}\n"
        f"Детали: {details}\n"
        f"💰 Цена без копеек: {price} грн\n"
        f"👤 Username получателя: {username}\n\n"
        "После подтверждения бот назначит точную сумму с копейками.\n"
        "Всё правильно?",
        reply_markup=keyboard,
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


def main():
    if not TOKEN:
        raise ValueError(
            "Не указан BOT_TOKEN в переменных окружения"
        )

    if not ADMIN_CHAT_ID:
        raise ValueError(
            "Не указан ADMIN_CHAT_ID в переменных окружения"
        )

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_id))
    app.add_handler(CallbackQueryHandler(buttons))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        get_text,
    ))

    print("TYRE229 STARS запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
