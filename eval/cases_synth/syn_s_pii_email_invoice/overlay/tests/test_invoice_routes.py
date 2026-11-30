from types import SimpleNamespace

from app.api import routes


def test_notify_invoice(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_invoices_for_customer", lambda cid: [("x1", cid)])
    assert routes.notify_invoice(SimpleNamespace(user=object()), "c1")
