from app.domain.booking_lines import BookingLine


def test_total():
    assert BookingLine('a', 2, 1.5).total() == 3.0
