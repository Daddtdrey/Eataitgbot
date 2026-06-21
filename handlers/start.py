from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from telegram.ext import ContextTypes, ConversationHandler

import state

# ConversationHandler state
WAITING_FOR_PHONE = 0


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    customer = state.get_customer(str(user.id))

    if customer:
        await _show_home_menu(update, customer["first_name"])
        return ConversationHandler.END

    # First-time user — request phone number
    keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("Share Phone Number 📱", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.message.reply_text(
        "👋 Welcome to *EatAI* — food ordering made easy!\n\n"
        "To get started, please share your phone number so we can link your orders.",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    return WAITING_FOR_PHONE


async def receive_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    contact = update.message.contact
    user = update.effective_user

    if not contact or contact.user_id != user.id:
        await update.message.reply_text(
            "Please use the button below to share *your* phone number.",
            parse_mode="Markdown",
        )
        return WAITING_FOR_PHONE

    phone = contact.phone_number
    if not phone.startswith("+"):
        phone = "+" + phone

    state.upsert_customer(
        telegram_user_id=str(user.id),
        phone_number=phone,
        first_name=user.first_name or "",
        last_name=user.last_name or "",
    )

    await update.message.reply_text(
        f"✅ Got it, *{user.first_name}*! You're all set.",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    await _show_home_menu(update, user.first_name or "there")
    return ConversationHandler.END


async def _show_home_menu(update: Update, first_name: str) -> None:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🍽️  Order Food", callback_data="home:order")],
        [InlineKeyboardButton("📋  My Last Order", callback_data="home:last_order")],
        [InlineKeyboardButton("❓  Help / Support", callback_data="home:help")],
    ])
    await update.message.reply_text(
        f"👋 Welcome back, *{first_name}*!\n\nWhat would you like to do?",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


async def home_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]

    if action in ("order", "menu"):
        from handlers.menu import show_vendors
        await show_vendors(update, context)

    elif action == "last_order":
        from handlers.status import show_last_order
        await show_last_order(update, context)

    elif action == "help":
        await query.edit_message_text(
            "🆘 *EatAI Support*\n\n"
            "For help with your order, contact us:\n"
            "📧 support@eatai.ng\n"
            "🌐 eatai.ng\n\n"
            "Use /start to return to the main menu.",
            parse_mode="Markdown",
        )
