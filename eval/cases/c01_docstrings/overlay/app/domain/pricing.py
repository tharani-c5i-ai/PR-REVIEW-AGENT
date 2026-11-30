"""Pricing rules. The business rules are documented in docs/ARCHITECTURE.md."""
from decimal import Decimal


def apply_discount(total: Decimal, percent: int) -> Decimal:
    """Return total reduced by percent (0-100 inclusive)."""
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return total * (Decimal(100) - Decimal(percent)) / Decimal(100)


def bulk_discount_percent(quantity: int) -> int:
    """Return the bulk discount percent for a line quantity."""
    if quantity >= 100:
        return 15
    if quantity >= 20:
        return 10
    return 0
