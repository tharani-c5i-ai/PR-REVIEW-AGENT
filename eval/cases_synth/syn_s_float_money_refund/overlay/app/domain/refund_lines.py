"""Refund line items."""
from dataclasses import dataclass


@dataclass
class RefundLine:
    sku: str
    quantity: int
    price: float

    def total(self) -> float:
        return self.price * self.quantity
