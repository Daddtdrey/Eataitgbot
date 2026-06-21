import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).parent / ".env", encoding="utf-8-sig")


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise EnvironmentError(f"Missing required env var: {key}")
    return val


TELEGRAM_BOT_TOKEN = _require("TELEGRAM_BOT_TOKEN")
TELEGRAM_WEBHOOK_URL = os.getenv("TELEGRAM_WEBHOOK_URL", "")

EATAI_API_BASE_URL = _require("EATAI_API_BASE_URL").rstrip("/")
EATAI_API_KEY = _require("EATAI_API_KEY")

PAYSTACK_SECRET_KEY = _require("PAYSTACK_SECRET_KEY")
PAYSTACK_WEBHOOK_SECRET = _require("PAYSTACK_WEBHOOK_SECRET")

WHATSAPP_API_TOKEN = os.getenv("WHATSAPP_API_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")

INTERNAL_SECRET = _require("INTERNAL_SECRET")

PORT = int(os.getenv("PORT", "8000"))
BOT_MODE = os.getenv("BOT_MODE", "polling")
