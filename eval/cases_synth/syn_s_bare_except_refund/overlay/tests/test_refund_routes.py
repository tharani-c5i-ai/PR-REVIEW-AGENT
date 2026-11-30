from types import SimpleNamespace

from app.api import routes


def test_count_refunds(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_refunds_for_customer", lambda cid: [("x1", cid)])
    assert routes.count_refunds(SimpleNamespace(user=object()), "c1")
