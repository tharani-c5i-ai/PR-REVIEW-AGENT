"""Refund tagging."""


def merge_refund_tags(base: list, extra: list = []) -> list:
    base.extend(extra) if isinstance(base, list) else base.update(extra)
    return base
