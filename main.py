"""
EatAI Telegram Bot — entry point.

Modes:
  polling (local dev) — bot polls Telegram + aiohttp server runs for internal callbacks
  webhook (production) — aiohttp server handles both Telegram updates and internal callbacks
"""
import asyncio
import logging

from aiohttp import web
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    filters,
)

import config
import state
from handlers.start import (
    start,
    receive_phone,
    home_menu_callback,
    WAITING_FOR_PHONE,
)
from handlers.menu import (
    show_vendors,
    vendor_selected,
    vendors_more,
    menu_more,
    item_selected,
    qty_change,
    qty_confirm,
)
from handlers.cart import (
    view_cart,
    set_fulfillment,
    receive_location,
    receive_address,
    remove_cart_item,
    clear_cart,
    ask_special_request,
    receive_special_request,
    WAITING_FOR_LOCATION,
    WAITING_FOR_ADDRESS,
    WAITING_FOR_SPECIAL_REQUEST,
)
from handlers.order import confirm_order, initiate_payment, cancel_order
from handlers.status import mark_received
from webhook_server import build_webhook_app

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def build_application() -> Application:
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    # ── /start ConversationHandler (phone capture) ─────────────────────────
    start_conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            WAITING_FOR_PHONE: [
                MessageHandler(filters.CONTACT, receive_phone),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True,
    )

    # ── Delivery: location → address ConversationHandler ───────────────────
    address_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(set_fulfillment, pattern=r"^fulfillment:")],
        states={
            WAITING_FOR_LOCATION: [
                MessageHandler(filters.LOCATION, receive_location),
            ],
            WAITING_FOR_ADDRESS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_address),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True,
    )

    # ── Special request ConversationHandler ────────────────────────────────
    special_request_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(ask_special_request, pattern=r"^cart:special_request$")],
        states={
            WAITING_FOR_SPECIAL_REQUEST: [
                MessageHandler(filters.TEXT, receive_special_request),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True,
    )

    app.add_handler(start_conv)
    app.add_handler(address_conv)
    app.add_handler(special_request_conv)

    app.add_handler(CallbackQueryHandler(home_menu_callback,  pattern=r"^home:"))
    app.add_handler(CallbackQueryHandler(vendor_selected,     pattern=r"^vendor:"))
    app.add_handler(CallbackQueryHandler(vendors_more,        pattern=r"^vendors_more:"))
    app.add_handler(CallbackQueryHandler(menu_more,           pattern=r"^menu_more:"))
    app.add_handler(CallbackQueryHandler(item_selected,       pattern=r"^item:"))
    app.add_handler(CallbackQueryHandler(qty_change,          pattern=r"^qty_(up|down|noop):"))
    app.add_handler(CallbackQueryHandler(qty_confirm,         pattern=r"^qty_confirm:"))
    app.add_handler(CallbackQueryHandler(view_cart,           pattern=r"^cart:view$"))
    app.add_handler(CallbackQueryHandler(clear_cart,          pattern=r"^cart:clear$"))
    app.add_handler(CallbackQueryHandler(remove_cart_item,    pattern=r"^cart:remove:"))
    app.add_handler(CallbackQueryHandler(confirm_order,       pattern=r"^cart:confirm$"))
    app.add_handler(CallbackQueryHandler(initiate_payment,    pattern=r"^order:pay$"))
    app.add_handler(CallbackQueryHandler(cancel_order,        pattern=r"^order:cancel$"))
    app.add_handler(CallbackQueryHandler(mark_received,       pattern=r"^order:received:"))

    return app


async def _start_callback_server(application: Application) -> web.AppRunner:
    """Start the aiohttp server that receives Firebase callbacks."""
    web_app = build_webhook_app(application)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", config.PORT)
    await site.start()
    logger.info("Internal callback server listening on port %d", config.PORT)
    return runner


async def run_polling(application: Application) -> None:
    """
    Polling mode (local dev):
    - aiohttp server runs on PORT for Firebase internal callbacks
    - PTB polls Telegram for updates
    Both run concurrently in the same event loop.
    """
    runner = await _start_callback_server(application)

    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    logger.info("Bot polling started. Press Ctrl+C to stop.")

    try:
        await asyncio.Event().wait()  # run forever
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await application.updater.stop()
        await application.stop()
        await application.shutdown()
        await runner.cleanup()


async def run_webhook(application: Application) -> None:
    """
    Webhook mode (production):
    - aiohttp server handles BOTH Telegram updates and Firebase callbacks
    """
    webhook_url = f"{config.TELEGRAM_WEBHOOK_URL}/telegram"
    await application.bot.set_webhook(webhook_url)
    logger.info("Telegram webhook set to %s", webhook_url)

    runner = await _start_callback_server(application)

    await application.initialize()
    await application.start()

    logger.info("Webhook server running on port %d", config.PORT)
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await application.stop()
        await application.shutdown()
        await runner.cleanup()


def main() -> None:
    state.init_db()
    application = build_application()

    if config.BOT_MODE == "webhook":
        asyncio.run(run_webhook(application))
    else:
        asyncio.run(run_polling(application))


if __name__ == "__main__":
    main()
