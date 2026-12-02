import pytest
from shop.inventory import Inventory


def test_available_unknown_sku_is_zero():
    assert Inventory().available("x") == 0


def test_reserve_reduces_stock():
    inv = Inventory({"a": 5})
    assert inv.reserve("a", 2) is True
    assert inv.available("a") == 3


def test_reserve_exact_stock_is_allowed():
    inv = Inventory({"a": 5})
    assert inv.reserve("a", 5) is True
    assert inv.available("a") == 0


def test_reserve_more_than_stock_fails_without_change():
    inv = Inventory({"a": 5})
    assert inv.reserve("a", 6) is False
    assert inv.available("a") == 5


def test_reserve_rejects_non_positive():
    with pytest.raises(ValueError):
        Inventory({"a": 5}).reserve("a", 0)


def test_restock_adds_to_existing():
    inv = Inventory({"a": 1})
    inv.restock("a", 4)
    assert inv.available("a") == 5


def test_restock_new_sku():
    inv = Inventory()
    inv.restock("n", 3)
    assert inv.available("n") == 3


def test_restock_rejects_non_positive():
    with pytest.raises(ValueError):
        Inventory().restock("a", -2)


def test_low_stock_threshold_is_inclusive():
    inv = Inventory({"a": 5, "b": 6, "c": 0})
    assert inv.low_stock() == ["a", "c"]


def test_low_stock_custom_threshold():
    assert Inventory({"a": 5, "b": 6}).low_stock(threshold=6) == ["a", "b"]


def test_inventory_copies_initial_stock():
    source = {"a": 2}
    inv = Inventory(source)
    inv.reserve("a", 1)
    assert source == {"a": 2}
