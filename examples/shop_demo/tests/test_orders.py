import pytest
from shop.inventory import Inventory
from shop.orders import OrderError, build_order

ITEM = {"sku": "pen", "unit_price": 2.0, "quantity": 10, "weight_kg": 0.1}


def stocked(qty=100):
    return Inventory({"pen": qty, "pad": qty})


def test_empty_order_rejected():
    with pytest.raises(OrderError):
        build_order([], stocked())


def test_insufficient_stock_rejected():
    with pytest.raises(OrderError):
        build_order([dict(ITEM, quantity=11)], Inventory({"pen": 10}))


def test_exact_stock_is_enough():
    inv = Inventory({"pen": 10})
    assert build_order([ITEM], inv)["subtotal"] == 19.0
    assert inv.available("pen") == 0


def test_order_reserves_stock():
    inv = stocked(50)
    build_order([ITEM], inv)
    assert inv.available("pen") == 40


def test_failed_order_does_not_touch_stock():
    inv = Inventory({"pen": 10, "pad": 0})
    with pytest.raises(OrderError):
        build_order([ITEM, {"sku": "pad", "unit_price": 1.0, "quantity": 1, "weight_kg": 0.2}], inv)
    assert inv.available("pen") == 10


def test_totals_with_shipping_below_free_threshold():
    order = build_order([ITEM], stocked())
    assert order == {"subtotal": 19.0, "shipping": 5.0, "total": 25.52}


def test_free_shipping_above_threshold():
    big = dict(ITEM, unit_price=10.0)
    order = build_order([big], stocked())
    assert order["shipping"] == 0.0 and order["subtotal"] == 95.0


def test_loyalty_discount_flows_into_order():
    order = build_order([dict(ITEM, unit_price=10.0)], stocked(), loyalty_years=5)
    assert order["subtotal"] == 90.0


def test_express_flows_into_order():
    order = build_order([ITEM], stocked(), express=True)
    assert order["shipping"] == 10.0


def test_multiple_items_sum_weight_and_subtotal():
    items = [ITEM, {"sku": "pad", "unit_price": 3.0, "quantity": 1, "weight_kg": 0.5}]
    order = build_order(items, stocked())
    assert order["subtotal"] == 22.0
