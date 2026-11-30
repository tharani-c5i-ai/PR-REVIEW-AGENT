from decimal import Decimal

from app.domain.pricing import apply_discount, bulk_discount_percent


def test_invoice_zero_discount_is_identity():
    assert apply_discount(Decimal("50"), 0) == Decimal("50")


def test_invoice_bulk_20():
    assert bulk_discount_percent(20) == 10
