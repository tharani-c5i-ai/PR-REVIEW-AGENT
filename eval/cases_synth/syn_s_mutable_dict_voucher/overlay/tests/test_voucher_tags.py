from app.domain.voucher_tags import merge_voucher_tags


def test_merge_voucher_tags_with_extra():
    assert merge_voucher_tags({}, {1: 2})
