"""Pricing rules. The business rules are documented in docs/ARCHITECTURE.md."""
from decimal import Decimal


def _validate_percent(percent: int) -> None:
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")


def apply_discount(total: Decimal, percent: int) -> Decimal:
    _validate_percent(percent)
    return total * (Decimal(100) - Decimal(percent)) / Decimal(100)


def bulk_discount_percent(quantity: int) -> int:
    if quantity >= 100:
        return 15
    if quantity >= 20:
        return 10
    return 0
