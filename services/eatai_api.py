"""
All HTTP calls to the EatAI backend (Firebase Cloud Functions botApi).
Base URL: https://us-central1-eatai-production-70b82.cloudfunctions.net/botApi

Raises httpx.HTTPStatusError on 4xx/5xx so callers can handle gracefully.
"""
import logging
import httpx
import config

logger = logging.getLogger(__name__)

_HEADERS = {
    "Authorization": f"Bearer {config.EATAI_API_KEY}",
    "Content-Type": "application/json",
}


async def get_vendors() -> list[dict]:
    """
    Returns list of vendor objects:
    [{id, name, prep_time, notification_channel, telegram_chat_id, whatsapp_number, ...}]
    """
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{config.EATAI_API_BASE_URL}/vendors", headers=_HEADERS)
        r.raise_for_status()
        return r.json()


async def get_menu(vendor_id: str) -> list[dict]:
    """
    Returns list of available menu items for a vendor:
    [{id, name, category, price, available, ...}]
    vendor_id is the vendor's Firestore document ID (the vendor name).
    """
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{config.EATAI_API_BASE_URL}/menu/{vendor_id}",
            headers=_HEADERS,
        )
        r.raise_for_status()
        return r.json()


async def create_order(payload: dict) -> dict:
    """
    POST /orders/create
    Returns {order_id, paystack_payment_url}
    """
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            f"{config.EATAI_API_BASE_URL}/orders/create",
            json=payload,
            headers=_HEADERS,
        )
        r.raise_for_status()
        return r.json()


async def update_order_status(order_id: str, status: str) -> None:
    """PATCH /orders/:id/status"""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.patch(
            f"{config.EATAI_API_BASE_URL}/orders/{order_id}/status",
            json={"status": status},
            headers=_HEADERS,
        )
        r.raise_for_status()


async def get_latest_order(telegram_user_id: str) -> dict | None:
    """GET /orders/latest/:telegramUserId — returns None if no orders exist."""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{config.EATAI_API_BASE_URL}/orders/latest/{telegram_user_id}",
            headers=_HEADERS,
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
