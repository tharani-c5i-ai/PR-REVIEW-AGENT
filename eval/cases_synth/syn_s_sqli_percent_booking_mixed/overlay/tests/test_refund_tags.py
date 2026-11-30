from app.domain.refund_tags import merge_refund_tags


def test_merge_refund_tags():
    assert merge_refund_tags({'a': 1}, {'b': 2}) == {'a': 1, 'b': 2}
