"""Booking line items."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class BookingLine:
    sku: str
    quantity: int
    price: Decimal

    def total(self) -> Decimal:
        return self.price * self.quantity
