from decimal import Decimal

import pytest

from app.domain.orders import MAX_ITEMS_PER_ORDER, Order, OrderItem, add_item


def make_item(i=0):
    return OrderItem(sku=f"sku-{i}", quantity=1, unit_price=Decimal("2.50"))


def test_total_sums_line_items():
    order = Order("o1", "c1", [make_item(1), make_item(2)])
    assert order.total() == Decimal("5.00")


def test_add_item_rejects_when_full():
    order = Order("o1", "c1")
    for i in range(MAX_ITEMS_PER_ORDER):
        add_item(order, make_item(i))
    with pytest.raises(ValueError):
        add_item(order, make_item(99))


def test_load_order_history_returns_ids(monkeypatch):
    from app.domain import orders

    monkeypatch.setattr(orders.db, "fetch_orders_for_customer", lambda cid: [("o1", cid), ("o2", cid)])
    assert orders.load_order_history("c1") == ["o1", "o2"]
