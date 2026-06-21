"""
Paystack integration:
- Initialize a transaction (returns authorization_url for customer)
- Verify webhook signature (HMAC-SHA512)
"""
import hashlib
import hmac
import logging
import httpx
import config

logger = logging.getLogger(__name__)

PAYSTACK_BASE = "https://api.paystack.co"


async def initialize_transaction(
    email: str,
    amount_kobo: int,
    reference: str,
    callback_url: str,
    metadata: dict | None = None,
) -> dict:
    """
    Creates a Paystack transaction.
    Returns full Paystack response data dict including authorization_url.
    amount_kobo: amount in kobo (Naira × 100).
    """
    payload = {
        "email": email,
        "amount": amount_kobo,
        "reference": reference,
        "callback_url": callback_url,
        "metadata": metadata or {},
    }
    headers = {
        "Authorization": f"Bearer {config.PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            f"{PAYSTACK_BASE}/transaction/initialize",
            json=payload,
            headers=headers,
        )
        r.raise_for_status()
        body = r.json()
        if not body.get("status"):
            raise ValueError(f"Paystack error: {body.get('message')}")
        return body["data"]


def verify_webhook_signature(raw_body: bytes, signature_header: str) -> bool:
    """
    Validates Paystack webhook using HMAC-SHA512.
    signature_header is the value of the x-paystack-signature header.
    """
    computed = hmac.new(
        config.PAYSTACK_WEBHOOK_SECRET.encode(),
        raw_body,
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(computed, signature_header)


def naira_to_kobo(naira: int) -> int:
    return naira * 100


def format_naira(naira: int) -> str:
    return f"₦{naira:,.0f}"
