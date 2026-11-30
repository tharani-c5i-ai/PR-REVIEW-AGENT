"""Ticket creation limits. A customer may create at most 5 tickets per day (inclusive: the 5th is allowed, the 6th is rejected)."""

MAX_TICKETS_PER_DAY = 5


def can_create_ticket(created_today: int) -> bool:
    return created_today < MAX_TICKETS_PER_DAY
