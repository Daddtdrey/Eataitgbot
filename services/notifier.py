"""
Vendor notification via Telegram (preferred) or WhatsApp Cloud API (fallback).
"""
import logging
import httpx
import config

logger = logging.getLogger(__name__)


def _order_notification_text(order: dict) -> str:
    items_lines = "\n".join(
        f"  • {i['name']} ×{i['qty']}" for i in order.get("items", [])
    )
    fulfillment = order.get("fulfillment_type", "pickup").title()
    address = order.get("delivery_address", "")
    delivery_line = f"🛵 Delivery to: {address}" if fulfillment == "Delivery" else "🏪 Pickup"

    return (
        f"🔔 *New Order — #{order['order_id']}*\n\n"
        f"👤 Customer: {order['customer_name']}\n"
        f"📞 Phone: {order.get('phone_number', 'N/A')}\n\n"
        f"*Items:*\n{items_lines}\n\n"
        f"*Total:* ₦{order.get('total_amount', 0):,}\n"
        f"{delivery_line}"
    )


async def notify_vendor_telegram(vendor_telegram_chat_id: str, order: dict, bot) -> bool:
    """Send order notification to vendor via Telegram bot."""
    try:
        await bot.send_message(
            chat_id=vendor_telegram_chat_id,
            text=_order_notification_text(order),
            parse_mode="Markdown",
        )
        logger.info("Telegram notification sent to vendor %s", vendor_telegram_chat_id)
        return True
    except Exception as e:
        logger.error("Failed to send Telegram notification to vendor %s: %s",
                     vendor_telegram_chat_id, e)
        return False


async def notify_vendor_whatsapp(vendor_phone: str, order: dict) -> bool:
    """Send order notification to vendor via WhatsApp Cloud API."""
    if not config.WHATSAPP_API_TOKEN or not config.WHATSAPP_PHONE_NUMBER_ID:
        logger.warning("WhatsApp credentials not configured — skipping WA notification.")
        return False

    # Strip markdown for WhatsApp plain text
    text = _order_notification_text(order).replace("*", "").replace("_", "")
    phone = vendor_phone.lstrip("+")

    payload = {
        "messaging_product": "whatsapp",
        "to": phone,
        "type": "text",
        "text": {"body": text},
    }
    headers = {
        "Authorization": f"Bearer {config.WHATSAPP_API_TOKEN}",
        "Content-Type": "application/json",
    }
    url = f"https://graph.facebook.com/v19.0/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(url, json=payload, headers=headers)
            r.raise_for_status()
        logger.info("WhatsApp notification sent to vendor %s", vendor_phone)
        return True
    except Exception as e:
        logger.error("Failed to send WhatsApp notification to %s: %s", vendor_phone, e)
        return False


async def notify_vendor(vendor: dict, order: dict, bot) -> bool:
    """
    Route notification to Telegram (preferred) or WhatsApp.
    vendor: {notification_channel: 'telegram'|'whatsapp', telegram_chat_id, whatsapp_number}
    """
    channel = vendor.get("notification_channel", "telegram")

    if channel == "telegram" and vendor.get("telegram_chat_id"):
        sent = await notify_vendor_telegram(vendor["telegram_chat_id"], order, bot)
        if sent:
            return True
        # Fall through to WhatsApp if Telegram fails
        logger.warning("Telegram failed, trying WhatsApp fallback for vendor %s", vendor.get("id"))

    if vendor.get("whatsapp_number"):
        return await notify_vendor_whatsapp(vendor["whatsapp_number"], order)

    logger.error("No valid notification channel for vendor %s", vendor.get("id"))
    return False
