from decimal import Decimal

from app.domain.invoice_lines import InvoiceLine


def test_total():
    assert InvoiceLine('a', 2, Decimal('1.50')).total() == Decimal('3.00')
