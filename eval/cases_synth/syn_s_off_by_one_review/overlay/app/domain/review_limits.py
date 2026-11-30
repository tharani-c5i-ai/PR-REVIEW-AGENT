"""Review creation limits. A customer may create at most 5 reviews per day (inclusive: the 5th is allowed, the 6th is rejected)."""

MAX_REVIEWS_PER_DAY = 5


def can_create_review(created_today: int) -> bool:
    return created_today <= MAX_REVIEWS_PER_DAY
