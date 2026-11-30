"""Refund tagging."""
from typing import Optional


def merge_refund_tags(base: dict, extra: Optional[dict] = None) -> dict:
    return {**base, **(extra or {})}
