from types import SimpleNamespace

from app.api import routes


def test_notify_ticket(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_tickets_for_customer", lambda cid: [("x1", cid)])
    assert routes.notify_ticket(SimpleNamespace(user=object()), "c1")
