from decimal import Decimal

from app.domain.voucher_lines import VoucherLine


def test_total():
    assert VoucherLine('a', 2, Decimal('1.50')).total() == Decimal('3.00')
