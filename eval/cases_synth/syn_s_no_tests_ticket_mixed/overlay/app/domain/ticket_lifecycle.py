"""Ticket lifecycle."""


def archive_ticket(item: dict) -> dict:
    """Mark an item archived."""
    return {**item, "archived": True}
