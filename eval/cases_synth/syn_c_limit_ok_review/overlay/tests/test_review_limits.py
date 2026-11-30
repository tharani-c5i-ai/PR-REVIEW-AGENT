from app.domain.review_limits import can_create_review


def test_first_is_allowed():
    assert can_create_review(0)


def test_sixth_is_rejected():
    assert not can_create_review(5)


def test_fifth_is_allowed():
    assert can_create_review(4)
