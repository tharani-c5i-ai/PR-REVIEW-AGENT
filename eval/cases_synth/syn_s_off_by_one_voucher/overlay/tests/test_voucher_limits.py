from app.domain.voucher_limits import can_create_voucher


def test_first_is_allowed():
    assert can_create_voucher(0)
