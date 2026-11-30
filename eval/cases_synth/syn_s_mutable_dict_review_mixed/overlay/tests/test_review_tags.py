from app.domain.review_tags import merge_review_tags


def test_merge_review_tags_with_extra():
    assert merge_review_tags({}, {1: 2})
