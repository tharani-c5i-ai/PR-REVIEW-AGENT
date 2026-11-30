from types import SimpleNamespace

from app.api import routes


def test_notify_shipment(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_shipments_for_customer", lambda cid: [("x1", cid)])
    assert routes.notify_shipment(SimpleNamespace(user=object()), "c1")
