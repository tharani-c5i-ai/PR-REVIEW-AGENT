from app.domain.ticket_limits import can_create_ticket


def test_first_is_allowed():
    assert can_create_ticket(0)


def test_sixth_is_rejected():
    assert not can_create_ticket(5)


def test_fifth_is_allowed():
    assert can_create_ticket(4)
