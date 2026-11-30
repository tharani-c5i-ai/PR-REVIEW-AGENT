"""Voucher tagging."""
from typing import Optional


def merge_voucher_tags(base: dict, extra: Optional[dict] = None) -> dict:
    return {**base, **(extra or {})}
