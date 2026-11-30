from app.domain.voucher_tags import merge_voucher_tags


def test_merge_voucher_tags():
    assert merge_voucher_tags({'a': 1}, {'b': 2}) == {'a': 1, 'b': 2}
