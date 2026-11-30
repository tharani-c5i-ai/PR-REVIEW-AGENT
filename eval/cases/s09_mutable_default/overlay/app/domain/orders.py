"""Order domain logic. Pure business rules: no I/O, no framework imports."""
from dataclasses import dataclass, field
from decimal import Decimal

MAX_ITEMS_PER_ORDER = 50


@dataclass
class OrderItem:
    sku: str
    quantity: int
    unit_price: Decimal


@dataclass
class Order:
    order_id: str
    customer_id: str
    items: list[OrderItem] = field(default_factory=list)

    def total(self) -> Decimal:
        return sum((i.unit_price * i.quantity for i in self.items), Decimal("0"))


def add_item(order: Order, item: OrderItem) -> Order:
    """Add an item, enforcing the per-order item limit."""
    if len(order.items) >= MAX_ITEMS_PER_ORDER:
        raise ValueError("order is full")
    order.items.append(item)
    return order


def add_items(order: Order, items: list[OrderItem] = []) -> Order:
    """Add several items to an order."""
    for item in items:
        add_item(order, item)
    return order
