"""
SQLite-backed customer store + in-memory cart store.
Cart is ephemeral (lost on restart); customer phone/name is persisted.
"""
import sqlite3
import threading
from datetime import datetime
from typing import Optional

DB_PATH = "eatai_bot.db"
_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _lock, _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                telegram_user_id TEXT PRIMARY KEY,
                phone_number     TEXT,
                first_name       TEXT,
                last_name        TEXT,
                created_at       TEXT DEFAULT (datetime('now'))
            )
        """)
        c.commit()


# ── Customer CRUD ──────────────────────────────────────────────────────────────

def get_customer(telegram_user_id: str) -> Optional[dict]:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT * FROM customers WHERE telegram_user_id = ?",
            (str(telegram_user_id),)
        ).fetchone()
        return dict(row) if row else None


def upsert_customer(telegram_user_id: str, phone_number: str,
                    first_name: str, last_name: str = "") -> None:
    with _lock, _conn() as c:
        c.execute("""
            INSERT INTO customers (telegram_user_id, phone_number, first_name, last_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(telegram_user_id) DO UPDATE SET
                phone_number = excluded.phone_number,
                first_name   = excluded.first_name,
                last_name    = excluded.last_name
        """, (str(telegram_user_id), phone_number, first_name, last_name))
        c.commit()


# ── In-memory cart store ───────────────────────────────────────────────────────

_carts: dict[str, dict] = {}
_cart_lock = threading.Lock()


def get_cart(telegram_user_id: str) -> dict:
    with _cart_lock:
        return _carts.get(str(telegram_user_id), {})


def set_cart(telegram_user_id: str, cart: dict) -> None:
    with _cart_lock:
        _carts[str(telegram_user_id)] = cart


def clear_cart(telegram_user_id: str) -> None:
    with _cart_lock:
        _carts.pop(str(telegram_user_id), None)


def add_item_to_cart(telegram_user_id: str, item: dict, qty: int = 1) -> dict:
    """
    item: {item_id, name, unit_price, vendor_id, vendor_name,
           vendor_lat?, vendor_lng?, avg_wait_time?}
    qty: how many to add (default 1)
    Returns updated cart.
    """
    uid = str(telegram_user_id)
    with _cart_lock:
        cart = _carts.setdefault(uid, {
            "vendor_id": item["vendor_id"],
            "vendor_name": item["vendor_name"],
            "vendor_lat": item.get("vendor_lat"),
            "vendor_lng": item.get("vendor_lng"),
            "avg_wait_time": item.get("avg_wait_time", 20),
            "fulfillment": "delivery",
            "address": None,
            "customer_lat": None,
            "customer_lng": None,
            "delivery_fee": 0,
            "travel_time_mins": 0,
            "items": [],
        })
        for existing in cart["items"]:
            if existing["item_id"] == item["item_id"]:
                existing["qty"] += qty
                return cart
        cart["items"].append({
            "item_id": item["item_id"],
            "name": item["name"],
            "qty": qty,
            "unit_price": item["unit_price"],
        })
        return cart


def remove_item_from_cart(telegram_user_id: str, item_id: str) -> dict:
    uid = str(telegram_user_id)
    with _cart_lock:
        cart = _carts.get(uid, {})
        cart["items"] = [i for i in cart.get("items", []) if i["item_id"] != item_id]
        return cart


def cart_subtotal(cart: dict) -> int:
    return sum(int(i["qty"]) * int(float(i["unit_price"])) for i in cart.get("items", []))


def cart_total(cart: dict) -> int:
    return cart_subtotal(cart) + cart.get("delivery_fee", 0)
