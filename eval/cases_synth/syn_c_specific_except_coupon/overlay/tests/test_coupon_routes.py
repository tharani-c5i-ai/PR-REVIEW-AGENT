from types import SimpleNamespace

from app.api import routes


def test_parse_coupons_falls_back_on_bad_limit(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_coupons_for_customer", lambda cid: [("x1", cid)] * 20)
    req = SimpleNamespace(user=object(), args={"limit": "abc"})
    assert len(routes.parse_coupons(req, "c1")["coupons"]) == 10
