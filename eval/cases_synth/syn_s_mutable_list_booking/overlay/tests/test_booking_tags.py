from app.domain.booking_tags import merge_booking_tags


def test_merge_booking_tags_with_extra():
    assert merge_booking_tags([], [1])
