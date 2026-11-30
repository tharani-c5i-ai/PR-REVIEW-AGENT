from types import SimpleNamespace

from app.api import routes


def test_get_order_count(monkeypatch):
    monkeypatch.setattr(routes.db, "count_orders_for_customer", lambda cid: 3)
    assert routes.get_order_count(SimpleNamespace(user=object()), "c1") == {"count": 3}
