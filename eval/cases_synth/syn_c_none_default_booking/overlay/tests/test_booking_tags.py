from app.domain.booking_tags import merge_booking_tags


def test_merge_booking_tags():
    assert merge_booking_tags({'a': 1}, {'b': 2}) == {'a': 1, 'b': 2}
