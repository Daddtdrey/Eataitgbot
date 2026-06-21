"""
Cart: view with direct remove buttons, delivery-only flow,
location sharing, delivery fee, and split prep vs delivery time.
"""
import logging
import math
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove,
)
from telegram.ext import ContextTypes, ConversationHandler

import state
from services.delivery import calculate_delivery_fee, haversine_km

logger = logging.getLogger(__name__)

WAITING_FOR_LOCATION        = 11
WAITING_FOR_ADDRESS         = 10
WAITING_FOR_SPECIAL_REQUEST = 12


# ── Time estimates ─────────────────────────────────────────────────────────────

def _travel_time_mins(distance_km: float) -> int:
    """Estimate rider travel time at avg 25 km/h, rounded to nearest 5 min, min 10."""
    mins = math.ceil(distance_km / 25 * 60)
    mins = max(round(mins / 5) * 5, 10)
    return mins


# ── Cart text ──────────────────────────────────────────────────────────────────

def _cart_text(cart: dict) -> str:
    vendor = cart.get("vendor_name", "")
    lines = [f"🛒  *Your Cart*  —  {vendor}\n"]

    for item in cart.get("items", []):
        subtotal = item["qty"] * item["unit_price"]
        lines.append(f"  • {item['name']}  ×{item['qty']}  —  ₦{subtotal:,}")

    subtotal    = state.cart_subtotal(cart)
    delivery_fee = cart.get("delivery_fee", 0)
    grand_total  = subtotal + delivery_fee
    prep_time    = int(cart.get("avg_wait_time") or 20)
    travel_time  = int(cart.get("travel_time_mins") or 0)
    delivery_eta = prep_time + travel_time

    lines.append(f"\n{'─' * 28}")
    lines.append(f"  Subtotal        ₦{subtotal:,}")

    if delivery_fee:
        lines.append(f"  Delivery fee    ₦{delivery_fee:,}")
    elif cart.get("customer_lat"):
        lines.append(f"  Delivery fee    *calculating...*")

    lines.append(f"{'─' * 28}")
    lines.append(f"  *Total          ₦{grand_total:,}*\n")

    addr = cart.get("address")
    if addr:
        lines.append(f"🛵  *Delivering to:*  {addr}")

    lines.append(f"👨‍🍳  *Prep time:*    ~{prep_time} mins")
    if travel_time:
        lines.append(f"🚴  *Delivery ETA:*  ~{delivery_eta} mins  _(prep + ride)_")

    note = cart.get("special_request")
    if note:
        lines.append(f"\n📝  *Special request:*  {note}")

    return "\n".join(lines)


def _cart_keyboard(cart: dict) -> InlineKeyboardMarkup:
    grand_total = state.cart_total(cart)
    rows = []

    # One remove button per item
    for item in cart.get("items", []):
        rows.append([InlineKeyboardButton(
            f"🗑️  Remove  {item['name']}  ×{item['qty']}",
            callback_data=f"cart:remove:{item['item_id']}",
        )])

    rows.append([
        InlineKeyboardButton("➕ Add More", callback_data=f"vendor:{cart['vendor_id']}:{cart['vendor_name']}"),
        InlineKeyboardButton("🗑️ Clear All", callback_data="cart:clear"),
    ])

    note_label = "✏️ Edit Request" if cart.get("special_request") else "📝 Special Request"
    rows.append([InlineKeyboardButton(note_label, callback_data="cart:special_request")])

    has_location = bool(cart.get("address"))
    if has_location:
        rows.append([InlineKeyboardButton(
            f"✅  Confirm & Pay  ₦{grand_total:,}",
            callback_data="cart:confirm",
        )])
    else:
        rows.append([InlineKeyboardButton(
            "📍  Set Delivery Location",
            callback_data="fulfillment:delivery",
        )])

    return InlineKeyboardMarkup(rows)


# ── View cart ──────────────────────────────────────────────────────────────────

async def view_cart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    uid = str(query.from_user.id)
    cart = state.get_cart(uid)

    if not cart or not cart.get("items"):
        await query.edit_message_text(
            "🛒 Your cart is empty.\n\nTap *Order Food* to browse.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🍽️  Order Food", callback_data="home:order"),
            ]]),
        )
        return

    await query.edit_message_text(
        _cart_text(cart),
        parse_mode="Markdown",
        reply_markup=_cart_keyboard(cart),
    )


# ── Fulfillment (delivery only) ────────────────────────────────────────────────

async def set_fulfillment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    uid = str(query.from_user.id)
    cart = state.get_cart(uid)
    cart["fulfillment"] = "delivery"
    state.set_cart(uid, cart)

    await query.edit_message_text(
        "📍 *Share your location* so we can calculate your delivery fee and estimated arrival time.",
        parse_mode="Markdown",
    )
    await query.message.reply_text(
        "Tap the button below 👇",
        reply_markup=ReplyKeyboardMarkup(
            [[KeyboardButton("📍  Share My Location", request_location=True)]],
            resize_keyboard=True,
            one_time_keyboard=True,
        ),
    )
    return WAITING_FOR_LOCATION


# ── Receive location ───────────────────────────────────────────────────────────

async def receive_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    uid = str(update.effective_user.id)
    loc = update.message.location
    cart = state.get_cart(uid)

    cart["customer_lat"] = loc.latitude
    cart["customer_lng"] = loc.longitude

    vendor_lat = cart.get("vendor_lat")
    vendor_lng = cart.get("vendor_lng")

    if vendor_lat and vendor_lng:
        distance  = haversine_km(loc.latitude, loc.longitude, vendor_lat, vendor_lng)
        fee       = calculate_delivery_fee(loc.latitude, loc.longitude, vendor_lat, vendor_lng)
        travel    = _travel_time_mins(distance)
        cart["delivery_fee"]      = fee
        cart["travel_time_mins"]  = travel
        fee_line = f"*₦{fee:,}*  (est. ride ~{travel} mins)"
    else:
        cart["delivery_fee"]     = 0
        cart["travel_time_mins"] = 0
        fee_line = "*to be confirmed*"

    state.set_cart(uid, cart)

    await update.message.reply_text(
        f"✅ Location received!\n"
        f"Delivery fee: {fee_line}\n\n"
        "Now type your *delivery address* — street, building name, or landmark — so the rider knows exactly where to go:",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    return WAITING_FOR_ADDRESS


# ── Receive text address ───────────────────────────────────────────────────────

async def receive_address(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    uid = str(update.effective_user.id)
    cart = state.get_cart(uid)
    cart["address"] = update.message.text.strip()
    state.set_cart(uid, cart)

    await update.message.reply_text(
        _cart_text(cart),
        parse_mode="Markdown",
        reply_markup=_cart_keyboard(cart),
    )
    return ConversationHandler.END


# ── Remove individual item ────────────────────────────────────────────────────

async def remove_cart_item(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    item_id = query.data.split(":", 2)[2]
    uid = str(query.from_user.id)
    cart = state.remove_item_from_cart(uid, item_id)

    if not cart.get("items"):
        state.clear_cart(uid)
        await query.edit_message_text(
            "🛒 Cart is now empty.\n\nUse /start to place a new order.",
        )
        return

    await query.edit_message_text(
        _cart_text(cart),
        parse_mode="Markdown",
        reply_markup=_cart_keyboard(cart),
    )


# ── Clear entire cart ─────────────────────────────────────────────────────────

async def clear_cart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    state.clear_cart(str(query.from_user.id))
    await query.edit_message_text(
        "🗑️ Cart cleared.\n\nUse /start to place a new order.",
    )


# ── Special request ───────────────────────────────────────────────────────────

async def ask_special_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    existing = state.get_cart(str(query.from_user.id)).get("special_request", "")
    prompt = (
        f"Current request: _{existing}_\n\n" if existing else ""
    ) + "Type your special request below (e.g. _no onions, extra spicy, allergy info_).\n\nSend /skip to remove any existing request."
    await query.edit_message_text(prompt, parse_mode="Markdown")
    return WAITING_FOR_SPECIAL_REQUEST


async def receive_special_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    uid  = str(update.effective_user.id)
    text = update.message.text.strip()
    cart = state.get_cart(uid)

    if text.lower() == "/skip":
        cart["special_request"] = ""
        note_line = "Special request removed."
    else:
        cart["special_request"] = text
        note_line = f"Got it: _{text}_"

    state.set_cart(uid, cart)
    await update.message.reply_text(
        f"📝 {note_line}",
        parse_mode="Markdown",
        reply_markup=_cart_keyboard(cart),
    )
    # Also send updated cart summary so they can see it reflected
    await update.message.reply_text(
        _cart_text(cart),
        parse_mode="Markdown",
        reply_markup=_cart_keyboard(cart),
    )
    return ConversationHandler.END
