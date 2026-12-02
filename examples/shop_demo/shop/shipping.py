"""Shipping cost and delivery estimates."""

FREE_SHIPPING_THRESHOLD = 50
MAX_WEIGHT_KG = 30


def shipping_cost(subtotal, weight_kg, express=False):
    if weight_kg > MAX_WEIGHT_KG:
        raise ValueError("parcel too heavy")
    if subtotal >= FREE_SHIPPING_THRESHOLD and not express:
        return 0.0
    base = 5.0 if weight_kg <= 1 else 5.0 + (weight_kg - 1) * 2.0
    return round(base * 2 if express else base, 2)


def estimated_days(distance_km, express=False):
    if distance_km < 0:
        raise ValueError("distance must be non-negative")
    days = 1 if distance_km <= 100 else 3 if distance_km <= 1000 else 7
    return max(1, days // 2) if express else days
