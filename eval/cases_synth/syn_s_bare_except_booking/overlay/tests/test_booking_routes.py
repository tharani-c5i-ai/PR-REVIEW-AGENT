from types import SimpleNamespace

from app.api import routes


def test_count_bookings(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_bookings_for_customer", lambda cid: [("x1", cid)])
    assert routes.count_bookings(SimpleNamespace(user=object()), "c1")
