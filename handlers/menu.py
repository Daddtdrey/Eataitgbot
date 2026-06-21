"""
Vendor selection → Menu with photos → Add to cart
Vendors shown as logo photo cards (paginated).
Menu items shown as individual photo cards with qty selector (paginated).
"""
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Chat
from telegram.ext import ContextTypes

import state
from services import eatai_api

logger = logging.getLogger(__name__)

ITEMS_PER_PAGE    = 4
VENDORS_PER_PAGE  = 4


def _vendor_logo(v: dict) -> str:
    for field in ("logoUrl", "logo", "imageUrl", "image", "coverImage", "photo", "thumbnail"):
        url = v.get(field, "")
        if url and url.startswith("http"):
            return url
    return ""


# ── Vendor list ────────────────────────────────────────────────────────────────

async def show_vendors(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat  = query.message.chat if query else update.message.chat

    if query:
        await query.answer()
        await query.edit_message_text("🏪 *Loading restaurants...*", parse_mode="Markdown")

    try:
        vendors = await eatai_api.get_vendors()
    except Exception as e:
        logger.error("Failed to fetch vendors: %s", e)
        await chat.send_message("⚠️ Could not load vendors right now. Please try again.")
        return

    if not vendors:
        await chat.send_message("😕 No restaurants are available right now. Check back soon!")
        return

    context.user_data["vendors_cache"] = vendors
    await _send_vendors_page(chat, context, start=0)


async def vendors_more(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    start = int(query.data.split(":")[1])
    await query.edit_message_text("⏳ Loading more restaurants...", reply_markup=None)
    await _send_vendors_page(
        query.message.chat, context, start=start, loading_msg=query.message
    )


async def _send_vendors_page(
    chat: Chat,
    context: ContextTypes.DEFAULT_TYPE,
    start: int,
    loading_msg=None,
) -> None:
    vendors = context.user_data.get("vendors_cache", [])
    total   = len(vendors)
    end     = min(start + VENDORS_PER_PAGE, total)
    has_more = end < total

    for v in vendors[start:end]:
        name     = v.get("name", "")
        prep     = int(v.get("avgWaitTime") or v.get("prep_time") or 20)
        logo_url = _vendor_logo(v)
        caption  = f"🏪 *{name}*\n⏱  Prep: ~{prep} mins"
        btn      = InlineKeyboardMarkup([[
            InlineKeyboardButton("🛒  Order from here", callback_data=f"vendor:{v['id']}:{name}")
        ]])

        if logo_url:
            try:
                await chat.send_photo(
                    photo=logo_url, caption=caption,
                    parse_mode="Markdown", reply_markup=btn,
                )
                continue
            except Exception as e:
                logger.warning("Vendor logo failed for %s: %s", name, e)

        await chat.send_message(caption, parse_mode="Markdown", reply_markup=btn)

    nav_rows = []
    if has_more:
        nav_rows.append([InlineKeyboardButton(
            f"See More ➡️  ({end}/{total} shown)",
            callback_data=f"vendors_more:{end}",
        )])
    nav_rows.append([InlineKeyboardButton("🏠 Home", callback_data="home:menu")])

    nav_text = f"📍 Showing *{end} of {total}* restaurants"
    if loading_msg:
        await loading_msg.edit_text(nav_text, parse_mode="Markdown",
                                    reply_markup=InlineKeyboardMarkup(nav_rows))
    else:
        await chat.send_message(nav_text, parse_mode="Markdown",
                                reply_markup=InlineKeyboardMarkup(nav_rows))


# ── Vendor selected → send full menu with photos ───────────────────────────────

async def vendor_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    _, vendor_id, vendor_name = query.data.split(":", 2)

    context.user_data["vendor_id"] = vendor_id
    context.user_data["vendor_name"] = vendor_name

    # Store vendor geo + wait time for delivery fee calculation
    vendors: list = context.user_data.get("vendors_cache", [])
    vendor_obj = next((v for v in vendors if v["id"] == vendor_id), {})
    context.user_data["vendor_lat"] = vendor_obj.get("lat") or vendor_obj.get("vendor_lat")
    context.user_data["vendor_lng"] = vendor_obj.get("lng") or vendor_obj.get("vendor_lng")
    context.user_data["avg_wait_time"] = int(vendor_obj.get("avgWaitTime") or vendor_obj.get("prep_time") or 20)

    try:
        items = await eatai_api.get_menu(vendor_id)
    except Exception as e:
        logger.error("Failed to fetch menu for vendor %s: %s", vendor_id, e)
        await query.message.reply_text("⚠️ Could not load menu. Please try again.")
        return

    available = [i for i in items if i.get("available", True)]

    if not available:
        await query.message.reply_text(f"😕 *{vendor_name}* has no items available right now.", parse_mode="Markdown")
        return

    context.user_data["menu_items"] = available

    # Send the first page of items
    await _send_menu_page(query.message.chat, context, vendor_id, vendor_name, start=0)


# ── "See More" pagination ──────────────────────────────────────────────────────

async def menu_more(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    _, vendor_id, start_str = query.data.split(":", 2)
    start = int(start_str)

    vendor_name = context.user_data.get("vendor_name", "")
    items = context.user_data.get("menu_items", [])

    # Edit old nav message to a plain divider while loading
    await query.edit_message_text("⏳ Loading more items...", reply_markup=None)

    await _send_menu_page(
        query.message.chat, context, vendor_id, vendor_name,
        start=start, loading_msg=query.message,
    )


# ── Core: send a page of item cards + nav message ─────────────────────────────

async def _send_menu_page(
    chat: Chat,
    context: ContextTypes.DEFAULT_TYPE,
    vendor_id: str,
    vendor_name: str,
    start: int,
    loading_msg=None,
) -> None:
    items = context.user_data.get("menu_items", [])
    total = len(items)
    end = min(start + ITEMS_PER_PAGE, total)
    page_items = items[start:end]
    has_more = end < total

    for item in page_items:
        name      = item.get("name", "")
        price     = int(float(item.get("price", 0)))
        image_url = item.get("imageUrl") or item.get("image_url") or ""
        caption   = f"*{name}*\n₦{price:,}"
        add_btn   = _qty_keyboard(str(item["id"]), qty=1)

        if image_url:
            try:
                await chat.send_photo(photo=image_url, caption=caption,
                                      parse_mode="Markdown", reply_markup=add_btn)
                continue
            except Exception as e:
                logger.warning("Photo send failed for %s, using text: %s", item["id"], e)

        await chat.send_message(caption, parse_mode="Markdown", reply_markup=add_btn)

    nav_rows = []
    if has_more:
        nav_rows.append([InlineKeyboardButton(
            f"See More ➡️  ({end}/{total} shown)",
            callback_data=f"menu_more:{vendor_id}:{end}",
        )])
    nav_rows.append([
        InlineKeyboardButton("🛒 View Cart", callback_data="cart:view"),
        InlineKeyboardButton("🏠 Home", callback_data="home:menu"),
    ])

    nav_text = f"📋 *{vendor_name}*  —  {end} of {total} items shown"
    if loading_msg:
        await loading_msg.edit_text(nav_text, parse_mode="Markdown",
                                    reply_markup=InlineKeyboardMarkup(nav_rows))
    else:
        await chat.send_message(nav_text, parse_mode="Markdown",
                                reply_markup=InlineKeyboardMarkup(nav_rows))


# ── Quantity selector helpers ──────────────────────────────────────────────────

def _qty_keyboard(item_id: str, qty: int) -> InlineKeyboardMarkup:
    qty = max(1, min(qty, 20))
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("➖", callback_data=f"qty_down:{item_id}:{qty}"),
            InlineKeyboardButton(f"  {qty}  ", callback_data=f"qty_noop:{item_id}:{qty}"),
            InlineKeyboardButton("➕", callback_data=f"qty_up:{item_id}:{qty}"),
        ],
        [InlineKeyboardButton(f"🛒  Add {qty} to Cart", callback_data=f"qty_confirm:{item_id}:{qty}")],
    ])


def _find_menu_item(context: ContextTypes.DEFAULT_TYPE, item_id: str) -> dict | None:
    return next(
        (i for i in context.user_data.get("menu_items", []) if str(i["id"]) == item_id),
        None,
    )


# ── item: → show qty selector (edit in place) ─────────────────────────────────

async def item_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    item_id = query.data.split(":", 1)[1]

    item = _find_menu_item(context, item_id)
    if not item:
        await query.answer("Item not found.", show_alert=True)
        return

    try:
        await query.edit_message_reply_markup(reply_markup=_qty_keyboard(item_id, qty=1))
    except Exception:
        pass


# ── qty_up / qty_down → adjust selector ───────────────────────────────────────

async def qty_change(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, item_id, qty_str = query.data.split(":", 2)
    qty = int(qty_str)

    if action == "qty_noop":
        await query.answer()
        return
    elif action == "qty_up":
        qty = min(qty + 1, 20)
    elif action == "qty_down":
        qty = max(qty - 1, 1)

    await query.answer()
    try:
        await query.edit_message_reply_markup(reply_markup=_qty_keyboard(item_id, qty))
    except Exception:
        pass


# ── qty_confirm → add N to cart ────────────────────────────────────────────────

async def qty_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, item_id, qty_str = query.data.split(":", 2)
    qty = int(qty_str)

    item = _find_menu_item(context, item_id)
    if not item:
        await query.answer("Item not found.", show_alert=True)
        return

    vendor_id = context.user_data.get("vendor_id")
    vendor_name = context.user_data.get("vendor_name", "")

    cart = state.add_item_to_cart(str(query.from_user.id), {
        "item_id": str(item["id"]),
        "name": item["name"],
        "unit_price": int(float(item.get("price", 0))),
        "vendor_id": vendor_id,
        "vendor_name": vendor_name,
        "vendor_lat": context.user_data.get("vendor_lat"),
        "vendor_lng": context.user_data.get("vendor_lng"),
        "avg_wait_time": context.user_data.get("avg_wait_time", 20),
    }, qty=qty)

    in_cart = next((i["qty"] for i in cart["items"] if i["item_id"] == str(item["id"])), qty)
    grand_total = state.cart_total(cart)

    # Show current in-cart count on the button, keep ability to add more
    updated = InlineKeyboardMarkup([[
        InlineKeyboardButton(f"✅  {in_cart} in cart", callback_data=f"qty_noop:{item_id}:{1}"),
        InlineKeyboardButton("➕ Add More", callback_data=f"item:{item_id}"),
    ]])
    try:
        await query.edit_message_reply_markup(reply_markup=updated)
    except Exception:
        pass

    await query.answer(f"✅ Added {qty}×  {item['name']}!   Cart: ₦{grand_total:,}")
