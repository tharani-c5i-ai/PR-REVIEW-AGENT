from types import SimpleNamespace

from app.api import routes


def test_delete_customer_orders(monkeypatch):
    monkeypatch.setattr(routes.db, "delete_orders_for_customer", lambda cid: 2)
    assert routes.delete_customer_orders(SimpleNamespace(user=object()), "c1") == {"deleted": 2}
