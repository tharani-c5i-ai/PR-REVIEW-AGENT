from types import SimpleNamespace

from app.api import routes


def test_list_reviews(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_reviews_for_customer", lambda cid: [("x1", cid)])
    assert routes.list_reviews(SimpleNamespace(user=object()), "c1")
