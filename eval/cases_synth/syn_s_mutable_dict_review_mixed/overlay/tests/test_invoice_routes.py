from types import SimpleNamespace

from app.api import routes


def test_list_invoices(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_invoices_for_customer", lambda cid: [("x1", cid)])
    assert routes.list_invoices(SimpleNamespace(user=object()), "c1")
