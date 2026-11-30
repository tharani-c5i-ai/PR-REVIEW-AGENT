from app.domain.invoice_limits import can_create_invoice


def test_first_is_allowed():
    assert can_create_invoice(0)


def test_sixth_is_rejected():
    assert not can_create_invoice(5)


def test_fifth_is_allowed():
    assert can_create_invoice(4)
