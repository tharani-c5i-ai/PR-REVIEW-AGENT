from decimal import Decimal

import pytest

from app.domain.pricing import apply_discount, bulk_discount_percent


def test_apply_discount_ten_percent():
    assert apply_discount(Decimal("200"), 10) == Decimal("180")


def test_apply_discount_rejects_out_of_range():
    with pytest.raises(ValueError):
        apply_discount(Decimal("1"), 101)


def test_bulk_discount_100():
    assert bulk_discount_percent(100) == 15


def test_bulk_discount_small_orders_have_no_discount():
    assert bulk_discount_percent(5) == 0


def test_bulk_discount_20_is_ten_percent():
    assert bulk_discount_percent(20) == 10


def test_bulk_discount_just_below_threshold():
    assert bulk_discount_percent(19) == 0
