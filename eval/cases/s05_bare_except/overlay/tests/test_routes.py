from types import SimpleNamespace

from app.api import routes


def test_count_customer_orders(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_orders_for_customer", lambda cid: [("o1", cid)])
    assert routes.count_customer_orders(SimpleNamespace(user=object()), "c1") == {"count": 1}
