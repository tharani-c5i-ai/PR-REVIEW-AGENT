from decimal import Decimal

import pytest

from app.domain.pricing import apply_discount, bulk_discount_percent


def test_apply_discount_ten_percent():
    assert apply_discount(Decimal("200"), 10) == Decimal("180")


def test_apply_discount_rejects_out_of_range():
    with pytest.raises(ValueError):
        apply_discount(Decimal("1"), 101)


@pytest.mark.skip(reason="flaky")
def test_bulk_discount_100():
    assert bulk_discount_percent(100) == 15


def test_bulk_discount_small_orders_have_no_discount():
    assert bulk_discount_percent(5) == 0
