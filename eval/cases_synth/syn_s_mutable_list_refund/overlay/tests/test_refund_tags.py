from app.domain.refund_tags import merge_refund_tags


def test_merge_refund_tags_with_extra():
    assert merge_refund_tags([], [1])
