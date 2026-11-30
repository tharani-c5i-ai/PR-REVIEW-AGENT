from types import SimpleNamespace

from app.api import routes


def test_list_refunds(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_refunds_for_customer", lambda cid: [("x1", cid)])
    assert routes.list_refunds(SimpleNamespace(user=object()), "c1")
