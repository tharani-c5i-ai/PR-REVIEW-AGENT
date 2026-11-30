"""Review tagging."""


def merge_review_tags(base: dict, extra: dict = {}) -> dict:
    base.extend(extra) if isinstance(base, list) else base.update(extra)
    return base
