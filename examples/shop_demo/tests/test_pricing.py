import pytest
from shop.pricing import add_tax, apply_discount, bulk_discount_percent, line_total, loyalty_discount_percent


def test_apply_discount_basic():
    assert apply_discount(200, 25) == 150.0


def test_apply_discount_zero_percent_keeps_price():
    assert apply_discount(80, 0) == 80.0


def test_apply_discount_full_percent_is_free():
    assert apply_discount(80, 100) == 0.0


def test_apply_discount_rejects_negative_percent():
    with pytest.raises(ValueError):
        apply_discount(10, -1)


def test_apply_discount_rejects_over_hundred():
    with pytest.raises(ValueError):
        apply_discount(10, 101)


def test_bulk_below_first_tier():
    assert bulk_discount_percent(9) == 0


def test_bulk_first_tier_boundary():
    assert bulk_discount_percent(10) == 5


def test_bulk_second_tier_boundary():
    assert bulk_discount_percent(50) == 10


def test_bulk_third_tier_boundary():
    assert bulk_discount_percent(100) == 20


def test_bulk_between_tiers():
    assert bulk_discount_percent(49) == 5
    assert bulk_discount_percent(99) == 10


def test_loyalty_new_customer():
    assert loyalty_discount_percent(1) == 0


def test_loyalty_two_year_boundary():
    assert loyalty_discount_percent(2) == 5


def test_loyalty_five_year_boundary():
    assert loyalty_discount_percent(5) == 10


def test_line_total_no_discount():
    assert line_total(10, 3) == 30.0


def test_line_total_uses_bulk_discount():
    assert line_total(10, 10) == 95.0


def test_line_total_uses_best_discount_not_stacked():
    assert line_total(10, 10, loyalty_years=5) == 90.0      # loyalty 10% beats bulk 5%, no stacking


def test_line_total_rejects_zero_quantity():
    with pytest.raises(ValueError):
        line_total(10, 0)


def test_add_tax_default_rate():
    assert add_tax(100) == 108.0


def test_add_tax_custom_rate():
    assert add_tax(100, 0.2) == 120.0
