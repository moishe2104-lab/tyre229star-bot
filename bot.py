```python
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
    """Кнопка повторного отправления безопасных шаблонных уведомлений."""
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
    """Подтверждает оплату и атомарно уменьшает остаток каталога."""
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
        "Остаток: /accountstock ID КОЛИЧЕСТВО",
        "Скрыть: /hideaccount ID",
        "Показать: /showaccount ID",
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
            await query.message.reply_text(
                f"❌ Заказ №{order_id} отмечен как невыполненный."
            )
        except Exception:
            logging.exception("Не удалось отправить сообщение админу")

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

        if not product or not product[5] or product[4] <= 0:
            await query.message.reply_text(
                "Эта позиция уже недоступна."
            )
            return

        _, title, description, price, stock, active = product

        buyer_tag = (
            f"@{user.username}"
            if user.username
            else str(user.id)
        )

        try:
            order_id, amount_kop = create_order(
                user_id=user.id,
                chat_id=query.message.chat_id,
                username=buyer_tag,
                stars=0,
                price=price,
                product_type="account",
                product_name=title,
                product_details=description,
                account_product_id=product_id,
            )

        except RuntimeError as error:
            await query.message.reply_text(str(error))
            return

        except Exception:
            logging.exception(
                "Не удалось создать заказ аккаунта"
            )
            await query.message.reply_text(
                "Не удалось оформить заявку. Попробуй позже."
            )
            return

        delayed = not store_is_open()
        opening_label = next_opening_label() if delayed else None

        admin_text = (
            "👤 НОВАЯ ЗАЯВКА НА TELEGRAM-АККАУНТ\n\n"
            f"🧾 Заказ №{order_id}\n"
            f"Позиция: {title}\n"
            f"Описание: {description}\n"
            f"Цена: {price} грн\n"
            f"К оплате: {format_amount(amount_kop)} грн\n"
            f"Покупатель: {buyer_tag}\n"
            f"Telegram ID: {user.id}\n"
            + (
                f"Магазин закрыт; обработать после {opening_label}.\n"
                if delayed else ""
            )
            + "Проверь поступление оплаты вручную. "
            "Не запрашивай у покупателя коды входа или пароли."
        )

        admin_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Оплата подтверждена",
                    callback_data=f"account_paid_{order_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "🚫 Отменить заявку",
                    callback_data=f"cancelorder_{order_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "📨 Написать покупателю",
                    callback_data=f"adminmsg_{order_id}",
                )
            ],
        ])

        await query.message.reply_text(
            f"✅ Заявка №{order_id} создана.\n\n"
            f"Товар: {escape(title)}\n"
            + payment_text(
                amount_kop,
                product_type="account",
                delayed=delayed,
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
                    "Не удалось отправить заявку админу %s",
                    admin_id,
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
            if delayed_order else ""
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
            [
                InlineKeyboardButton(
                    "📨 Написать покупателю",
                    callback_data=f"adminmsg_{order_id}",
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

    # ---------- МАСТЕР ДОБАВЛЕНИЯ ПОЗИЦИИ В КАТАЛОГ ----------

    account_step = context.user_data.get("account_add_step")

    if account_step:
        if user.id not in ADMIN_IDS:
            context.user_data.pop("account_add_step", None)
            context.user_data.pop("account_add_data", None)
            return

        value = (message.text or "").strip()
        data = context.user_data.setdefault("account_add_data", {})

        if account_step == "title":
            if not value or len(value) > 100:
                await message.reply_text(
                    "Название должно быть от 1 до 100 символов. Введи ещё раз."
                )
                return

            data["title"] = value
            context.user_data["account_add_step"] = "description"

            await message.reply_text(
                "Введи описание позиции (до 800 символов). "
                "Не указывай телефоны, пароли или коды входа."
            )
            return

        if account_step == "description":
            if len(value) > 800:
                await message.reply_text(
                    "Описание слишком длинное. Максимум 800 символов."
                )
                return

            data["description"] = value or "Описание не указано."
            context.user_data["account_add_step"] = "price"

            await message.reply_text(
                "Введи цену в гривнах целым числом, например 250."
            )
            return

        if account_step == "price":
            if not value.isdigit() or not (1 <= int(value) <= 1000000):
                await message.reply_text(
                    "Введи цену целым числом от 1 до 1000000 грн."
                )
                return

            data["price"] = int(value)
            context.user_data["account_add_step"] = "stock"

            await message.reply_text(
                "Введи количество в наличии (целое число от 0 до 100000)."
            )
            return

        if account_step == "stock":
            if not value.isdigit() or not (0 <= int(value) <= 100000):
                await message.reply_text(
                    "Введи количество от 0 до 100000."
                )
                return

            data["stock"] = int(value)

            try:
                product_id = add_account_product(
                    data["title"],
                    data["description"],
                    data["price"],
                    data["stock"],
                )

            except Exception:
                logging.exception(
                    "Не удалось добавить позицию аккаунта"
                )

                await message.reply_text(
                    "Не удалось сохранить позицию в базе данных."
                )

                context.user_data.pop("account_add_step", None)
                context.user_data.pop("account_add_data", None)
                return

            context.user_data.pop("account_add_step", None)
            context.user_data.pop("account_add_data", None)

            await message.reply_text(
                f"✅ Позиция добавлена в каталог. ID: {product_id}\n\n"
                f"Название: {data['title']}\n"
                f"Цена: {data['price']} грн\n"
                f"Наличие: {data['stock']}\n\n"
                f"Изменить остаток: /accountstock {product_id} КОЛИЧЕСТВО\n"
                f"Скрыть: /hideaccount {product_id}"
            )
            return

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
                    reply_markup=admin_message_keyboard(order_id),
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
            logging.exception(
                "Не удалось получить список пользователей"
            )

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

    app.add_handler(CommandHandler("addaccount", add_account_command))
    app.add_handler(CommandHandler("accounts", list_accounts_command))
    app.add_handler(CommandHandler("accountstock", account_stock_command))
    app.add_handler(CommandHandler("hideaccount", hide_account_command))
    app.add_handler(CommandHandler("showaccount", show_account_command))
    app.add_handler(CommandHandler("canceladdaccount", cancel_add_account_command))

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
