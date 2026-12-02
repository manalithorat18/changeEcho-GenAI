"""Order assembly: combines pricing, inventory and shipping."""
from shop.pricing import add_tax, line_total
from shop.shipping import shipping_cost


class OrderError(Exception):
    pass


def build_order(items, inventory, loyalty_years=0, express=False):
    if not items:
        raise OrderError("empty order")
    for item in items:
        if inventory.available(item["sku"]) < item["quantity"]:
            raise OrderError(f"insufficient stock for {item['sku']}")
    subtotal = sum(line_total(i["unit_price"], i["quantity"], loyalty_years) for i in items)
    weight = sum(i["weight_kg"] * i["quantity"] for i in items)
    shipping = shipping_cost(subtotal, weight, express)
    total = add_tax(subtotal) + shipping
    for item in items:
        inventory.reserve(item["sku"], item["quantity"])
    return {"subtotal": round(subtotal, 2), "shipping": shipping, "total": round(total, 2)}
