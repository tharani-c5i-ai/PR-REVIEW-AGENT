"""Booking tagging."""


def merge_booking_tags(base: list, extra: list = []) -> list:
    base.extend(extra) if isinstance(base, list) else base.update(extra)
    return base
