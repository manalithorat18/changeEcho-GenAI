import pytest
from shop.shipping import estimated_days, shipping_cost


def test_free_shipping_at_threshold():
    assert shipping_cost(50, 1) == 0.0


def test_not_free_just_below_threshold():
    assert shipping_cost(49.99, 1) == 5.0


def test_light_parcel_flat_rate():
    assert shipping_cost(10, 1) == 5.0


def test_heavier_parcel_adds_per_kg():
    assert shipping_cost(10, 4) == 11.0


def test_express_doubles_cost():
    assert shipping_cost(10, 1, express=True) == 10.0


def test_express_is_never_free():
    assert shipping_cost(500, 1, express=True) == 10.0


def test_weight_limit_is_inclusive():
    assert shipping_cost(10, 30) == 63.0


def test_over_weight_limit_rejected():
    with pytest.raises(ValueError):
        shipping_cost(10, 31)


def test_estimated_days_local():
    assert estimated_days(100) == 1


def test_estimated_days_regional():
    assert estimated_days(101) == 3
    assert estimated_days(1000) == 3


def test_estimated_days_far():
    assert estimated_days(1001) == 7


def test_estimated_days_express_is_faster():
    assert estimated_days(500, express=True) == 1
    assert estimated_days(5000, express=True) == 3


def test_estimated_days_rejects_negative():
    with pytest.raises(ValueError):
        estimated_days(-1)
