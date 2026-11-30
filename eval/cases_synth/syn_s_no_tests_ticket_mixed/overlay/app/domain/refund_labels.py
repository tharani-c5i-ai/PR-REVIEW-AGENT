"""Refund labels."""


def _clean(raw: str) -> str:
    return " ".join(raw.split())


def format_refund_label(raw: str) -> str:
    return _clean(raw).title()
