"""
aiohttp server handling two endpoints:

1. POST /telegram  — Telegram webhook (bot updates)
2. POST /internal/order-paid — Called by EatAI backend after Paystack confirms payment
"""
import json
import logging

from aiohttp import web
from telegram import Update
from telegram.ext import Application

import config
from handlers.status import (
    send_payment_confirmed,
    send_vendor_notified,
    send_out_for_delivery,
    send_ready_for_pickup,
)
from services import eatai_api, notifier

logger = logging.getLogger(__name__)


def build_webhook_app(application: Application) -> web.Application:
    app = web.Application()
    app["ptb_app"] = application
    app.router.add_post("/telegram", telegram_handler)
    app.router.add_post("/internal/order-paid", order_paid_handler)
    app.router.add_post("/internal/order-status", order_status_handler)
    app.router.add_get("/health", health_handler)
    return app


async def telegram_handler(request: web.Request) -> web.Response:
    """Forward raw Telegram update to python-telegram-bot."""
    application: Application = request.app["ptb_app"]
    try:
        data = await request.json()
        update = Update.de_json(data, application.bot)
        await application.process_update(update)
    except Exception as e:
        logger.error("Error processing Telegram update: %s", e)
    return web.Response(status=200)


async def order_paid_handler(request: web.Request) -> web.Response:
    """
    Called by EatAI backend after Paystack webhook confirms payment.
    Expected body:
    {
        "secret": "...",
        "order_id": "EAT-XXXX",
        "telegram_chat_id": "123456789",
        "vendor": { id, name, notification_channel, telegram_chat_id, whatsapp_number },
        "order": { order_id, customer_name, phone_number, items, total_amount,
                   fulfillment_type, delivery_address }
    }
    """
    # Verify internal secret
    secret = request.headers.get("X-Internal-Secret", "")
    if secret != config.INTERNAL_SECRET:
        return web.Response(status=401, text="Unauthorized")

    application: Application = request.app["ptb_app"]
    bot = application.bot

    try:
        body = await request.json()
    except Exception:
        return web.Response(status=400, text="Invalid JSON")

    order_id = body.get("order_id")
    chat_id = body.get("telegram_chat_id")
    vendor = body.get("vendor", {})
    order = body.get("order", {})

    if not order_id or not chat_id:
        return web.Response(status=400, text="Missing order_id or telegram_chat_id")

    try:
        # Step 1: Tell customer payment was received
        await send_payment_confirmed(bot, chat_id, order_id)

        # Step 2: Notify vendor
        notified = await notifier.notify_vendor(vendor, order, bot)

        # Step 3: Update order status on backend
        new_status = "vendor_notified" if notified else "paid"
        await eatai_api.update_order_status(order_id, new_status)

        # Step 4: Tell customer vendor was notified
        if notified:
            await send_vendor_notified(
                bot, chat_id, order_id,
                vendor_name=vendor.get("name", "Your vendor"),
            )
        else:
            await bot.send_message(
                chat_id=chat_id,
                text=(
                    f"✅ *Order #{order_id} confirmed!*\n\n"
                    "We're coordinating with your vendor. "
                    "You'll hear from us shortly!"
                ),
                parse_mode="Markdown",
            )

    except Exception as e:
        logger.error("Error in order-paid handler for order %s: %s", order_id, e)
        return web.Response(status=500, text="Internal error")

    return web.Response(status=200, text="OK")


async def order_status_handler(request: web.Request) -> web.Response:
    """
    Called by EatAI backend when vendor marks order as out_for_delivery
    or ready_for_pickup.
    Body: { secret, order_id, telegram_chat_id, status }
    """
    secret = request.headers.get("X-Internal-Secret", "")
    if secret != config.INTERNAL_SECRET:
        return web.Response(status=401, text="Unauthorized")

    application: Application = request.app["ptb_app"]
    bot = application.bot

    try:
        body = await request.json()
    except Exception:
        return web.Response(status=400, text="Invalid JSON")

    order_id = body.get("order_id")
    chat_id = body.get("telegram_chat_id")
    status = body.get("status")

    try:
        if status == "out_for_delivery":
            await send_out_for_delivery(bot, chat_id, order_id)
        elif status == "ready_for_pickup":
            await send_ready_for_pickup(bot, chat_id, order_id)
    except Exception as e:
        logger.error("Error sending status update for order %s: %s", order_id, e)
        return web.Response(status=500, text="Internal error")

    return web.Response(status=200, text="OK")


async def health_handler(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})
