"""
Post-payment status messages and order tracking.
"""
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

import state
from services import eatai_api

logger = logging.getLogger(__name__)

STATUS_EMOJI = {
    "pending": "⏳",
    "paid": "💳",
    "vendor_notified": "✅",
    "out_for_delivery": "🛵",
    "ready_for_pickup": "📦",
    "completed": "🎉",
    "cancelled": "❌",
}


async def show_last_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    uid = str(query.from_user.id)

    try:
        order = await eatai_api.get_latest_order(uid)
    except Exception as e:
        logger.error("Failed to fetch last order for %s: %s", uid, e)
        await query.edit_message_text("⚠️ Could not load your order. Please try again.")
        return

    if not order:
        await query.edit_message_text(
            "📋 You haven't placed any orders yet.\n\nUse /start to order!",
        )
        return

    status = order.get("status", "pending")
    emoji = STATUS_EMOJI.get(status, "•")
    items_text = "\n".join(
        f"  • {i['name']} ×{i['qty']}" for i in order.get("items", [])
    )

    text = (
        f"📋 *Last Order — #{order['order_id']}*\n\n"
        f"🏪 {order.get('vendor_name', 'N/A')}\n"
        f"{items_text}\n\n"
        f"*Total:* ₦{order.get('total_amount', 0):,}\n"
        f"*Status:* {emoji} {status.replace('_', ' ').title()}"
    )

    buttons = [[InlineKeyboardButton("🏠 Back to Menu", callback_data="home:order")]]

    # If delivered, offer mark-as-received
    if status == "out_for_delivery":
        buttons.insert(0, [InlineKeyboardButton(
            "✅ Mark as Received",
            callback_data=f"order:received:{order['order_id']}"
        )])

    await query.edit_message_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def mark_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    order_id = query.data.split(":")[2]

    try:
        await eatai_api.update_order_status(order_id, "completed")
    except Exception as e:
        logger.error("Failed to mark order %s received: %s", order_id, e)
        await query.edit_message_text("⚠️ Could not update order. Please contact support.")
        return

    await query.edit_message_text(
        f"🎉 *Enjoy your meal!*\n\nOrder *#{order_id}* is marked as complete.\n\n"
        "Thank you for ordering with EatAI! 🍽️",
        parse_mode="Markdown",
    )


async def send_payment_confirmed(bot, chat_id: str, order_id: str) -> None:
    """Called by webhook server after payment is confirmed."""
    await bot.send_message(
        chat_id=chat_id,
        text=(
            "⏳ *Payment received!* We're notifying your vendor now..."
        ),
        parse_mode="Markdown",
    )


async def send_vendor_notified(bot, chat_id: str, order_id: str, vendor_name: str, est_time: str = "~20") -> None:
    """Called by webhook server after vendor has been notified."""
    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Order Confirmed!*\n\n"
            f"*{vendor_name}* has been notified and is preparing your meal.\n"
            f"Order: *#{order_id}*  |  Est. ready: *{est_time} mins*\n\n"
            "We'll let you know when it's on its way! 🛵"
        ),
        parse_mode="Markdown",
    )


async def send_out_for_delivery(bot, chat_id: str, order_id: str) -> None:
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Mark as Received", callback_data=f"order:received:{order_id}")]
    ])
    await bot.send_message(
        chat_id=chat_id,
        text="🛵 *Your order is on its way!*\n\nTap below once you've received it.",
        parse_mode="Markdown",
        reply_markup=buttons,
    )


async def send_ready_for_pickup(bot, chat_id: str, order_id: str) -> None:
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Mark as Received", callback_data=f"order:received:{order_id}")]
    ])
    await bot.send_message(
        chat_id=chat_id,
        text="📦 *Your order is ready for pickup!*\n\nHead over to collect it.",
        parse_mode="Markdown",
        reply_markup=buttons,
    )
