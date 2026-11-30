from types import SimpleNamespace

from app.api import routes


def test_audit_refunds(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_refunds_for_customer", lambda cid: [("x1", cid)])
    assert routes.audit_refunds(SimpleNamespace(user=object()), "c1")
