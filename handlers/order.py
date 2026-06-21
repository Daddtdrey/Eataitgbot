"""
Order confirmation, Paystack payment link generation, and order submission.
"""
import logging
import uuid
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

import state
from services import eatai_api, paystack

logger = logging.getLogger(__name__)


def _order_summary_text(cart: dict, customer: dict) -> str:
    lines = [f"📋 *Order Summary*\n", f"🏪 *{cart.get('vendor_name', '')}*"]

    lines.append(f"🛵 Delivery to: {cart.get('address', 'N/A')}")

    lines.append("")
    for item in cart.get("items", []):
        lines.append(f"  • {item['name']}  ×{item['qty']}  —  ₦{item['qty'] * item['unit_price']:,}")

    subtotal     = state.cart_subtotal(cart)
    delivery_fee = cart.get("delivery_fee", 0)
    total        = subtotal + delivery_fee

    lines.append(f"\n{'─'*26}")
    lines.append(f"  Subtotal        ₦{subtotal:,}")
    lines.append(f"  Delivery fee    ₦{delivery_fee:,}")
    lines.append(f"  *Total          ₦{total:,}*")
    prep_time   = int(cart.get("avg_wait_time") or 20)
    travel_time = int(cart.get("travel_time_mins") or 0)
    lines.append(f"👨‍🍳 Prep: ~{prep_time} mins")
    if travel_time:
        lines.append(f"🚴 Delivery ETA: ~{prep_time + travel_time} mins  _(prep + ride)_")

    note = cart.get("special_request", "").strip()
    if note:
        lines.append(f"\n📝 *Special request:* {note}")

    return "\n".join(lines)


async def confirm_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    uid = str(query.from_user.id)
    cart = state.get_cart(uid)

    if not cart or not cart.get("items"):
        await query.edit_message_text("🛒 Your cart is empty. Use /start to order.")
        return

    customer = state.get_customer(uid)
    summary = _order_summary_text(cart, customer)

    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"💳 Pay ₦{state.cart_total(cart):,}",
            callback_data="order:pay"
        )],
        [InlineKeyboardButton("← Edit Cart", callback_data="cart:view")],
    ])

    await query.edit_message_text(
        summary + "\n\n_Tap Pay to proceed to checkout._",
        parse_mode="Markdown",
        reply_markup=buttons,
    )


async def initiate_payment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Generating your payment link...")
    uid = str(query.from_user.id)
    cart = state.get_cart(uid)
    customer = state.get_customer(uid)

    if not cart or not cart.get("items"):
        await query.edit_message_text("🛒 Your cart is empty. Use /start to order.")
        return

    total = state.cart_total(cart)
    reference = f"EATAI-{uuid.uuid4().hex[:12].upper()}"
    email = f"{uid}@eatai.tg"  # placeholder — Paystack requires email
    callback_url = f"https://eatai.ng/order-success?ref={reference}"

    try:
        # 1. Create order on EatAI backend first to get order_id
        order_payload = {
            "customer_name": f"{customer['first_name']} {customer.get('last_name', '')}".strip(),
            "telegram_user_id": uid,
            "telegram_chat_id": str(query.message.chat_id),
            "phone_number": customer.get("phone_number", ""),
            "vendor_id": cart["vendor_id"],
            "fulfillment_type": cart.get("fulfillment", "delivery"),
            "delivery_address": cart.get("address"),
            "customer_lat": cart.get("customer_lat"),
            "customer_lng": cart.get("customer_lng"),
            "delivery_fee": cart.get("delivery_fee", 0),
            "items": cart["items"],
            "special_request": cart.get("special_request", ""),
            "total_amount": total,
            "paystack_reference": reference,
            "callback_url": callback_url,
        }
        order_data = await eatai_api.create_order(order_payload)
        order_id = order_data["order_id"]
        context.user_data["pending_order_id"] = order_id

        # 2. Initialize Paystack transaction
        ps_data = await paystack.initialize_transaction(
            email=email,
            amount_kobo=paystack.naira_to_kobo(total),
            reference=reference,
            callback_url=callback_url,
            metadata={
                "order_id": order_id,
                "telegram_chat_id": str(query.message.chat_id),
                "customer_name": order_payload["customer_name"],
            },
        )
        payment_url = ps_data["authorization_url"]

    except Exception as e:
        logger.error("Payment initiation failed for user %s: %s", uid, e)
        await query.edit_message_text(
            "⚠️ We couldn't generate your payment link. Please try again or contact support@eatai.ng."
        )
        return

    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💳 Pay ₦{total:,} on Paystack", url=payment_url)],
        [InlineKeyboardButton("❌ Cancel Order", callback_data="order:cancel")],
    ])

    await query.edit_message_text(
        f"🔐 *Secure Payment*\n\n"
        f"Order *#{order_id}* — Total: *₦{total:,}*\n\n"
        f"Tap the button below to complete your payment on Paystack.\n"
        f"_Your order will be confirmed automatically once payment is received._",
        parse_mode="Markdown",
        reply_markup=buttons,
    )


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    order_id = context.user_data.pop("pending_order_id", None)

    if order_id:
        try:
            await eatai_api.update_order_status(order_id, "cancelled")
        except Exception as e:
            logger.warning("Could not cancel order %s on backend: %s", order_id, e)

    state.clear_cart(str(query.from_user.id))
    await query.edit_message_text(
        "❌ Order cancelled. Use /start to place a new order anytime."
    )
