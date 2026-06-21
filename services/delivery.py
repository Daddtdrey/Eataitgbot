"""
Delivery fee calculation — mirrors the existing Firebase Cloud Function logic.
baseFee=1100, perKmRate=300, maxFee=3000, rounded to nearest ₦50.
"""
import math


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlng / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_delivery_fee(
    customer_lat: float, customer_lng: float,
    vendor_lat: float, vendor_lng: float,
    base_fee: int = 1100,
    per_km_rate: int = 300,
    max_fee: int = 3000,
) -> int:
    distance = haversine_km(customer_lat, customer_lng, vendor_lat, vendor_lng)
    fee = base_fee + (distance * per_km_rate)
    fee = min(fee, max_fee)
    fee = round(fee / 50) * 50
    return int(fee)
