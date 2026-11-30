from decimal import Decimal

from app.domain.booking_lines import BookingLine


def test_total():
    assert BookingLine('a', 2, Decimal('1.50')).total() == Decimal('3.00')
