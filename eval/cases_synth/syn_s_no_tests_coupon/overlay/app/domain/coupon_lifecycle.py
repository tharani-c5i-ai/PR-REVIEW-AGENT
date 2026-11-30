"""Coupon lifecycle."""


def archive_coupon(item: dict) -> dict:
    """Mark an item archived."""
    return {**item, "archived": True}
