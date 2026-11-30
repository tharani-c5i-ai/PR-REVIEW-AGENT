"""Booking line items."""
from dataclasses import dataclass


@dataclass
class BookingLine:
    sku: str
    quantity: int
    price: float

    def total(self) -> float:
        return self.price * self.quantity
