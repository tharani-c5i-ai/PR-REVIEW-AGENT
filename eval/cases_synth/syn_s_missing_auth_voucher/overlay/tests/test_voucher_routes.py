from types import SimpleNamespace

from app.api import routes


def test_list_vouchers(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_vouchers_for_customer", lambda cid: [("x1", cid)])
    assert routes.list_vouchers(SimpleNamespace(user=object()), "c1")
