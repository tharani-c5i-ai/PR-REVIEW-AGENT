from types import SimpleNamespace

from app.api import routes


def test_list_coupons(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_coupons_for_customer", lambda cid: [("x1", cid)])
    assert routes.list_coupons(SimpleNamespace(user=object()), "c1")
