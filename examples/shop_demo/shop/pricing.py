"""Discount, loyalty and tax rules."""

TAX_RATE = 0.08


def apply_discount(price, percent):
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return round(price * (1 - percent / 100), 2)


def bulk_discount_percent(quantity):
    if quantity >= 100:
        return 20
    if quantity >= 50:
        return 10
    if quantity >= 10:
        return 5
    return 0


def loyalty_discount_percent(years):
    if years >= 5:
        return 10
    if years >= 2:
        return 5
    return 0


def line_total(unit_price, quantity, loyalty_years=0):
    """Best of the bulk and loyalty discounts (they do not stack)."""
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    percent = max(bulk_discount_percent(quantity), loyalty_discount_percent(loyalty_years))
    return apply_discount(unit_price * quantity, percent)


def add_tax(amount, rate=TAX_RATE):
    return round(amount * (1 + rate), 2)
