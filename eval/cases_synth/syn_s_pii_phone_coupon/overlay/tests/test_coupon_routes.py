from types import SimpleNamespace

from app.api import routes


def test_notify_coupon(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_coupons_for_customer", lambda cid: [("x1", cid)])
    assert routes.notify_coupon(SimpleNamespace(user=object()), "c1")
