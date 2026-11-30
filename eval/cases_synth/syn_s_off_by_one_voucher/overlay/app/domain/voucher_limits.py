"""Voucher creation limits. A customer may create at most 5 vouchers per day (inclusive: the 5th is allowed, the 6th is rejected)."""

MAX_VOUCHERS_PER_DAY = 5


def can_create_voucher(created_today: int) -> bool:
    return created_today <= MAX_VOUCHERS_PER_DAY
