from types import SimpleNamespace

from app.api import routes


def test_show_tickets(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_tickets_for_customer", lambda cid: [("x1", cid)])
    assert routes.show_tickets(SimpleNamespace(user=object()), "c1")
