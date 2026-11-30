from app.infra import db


def test_fetch_reviews_for_customer_is_exposed():
    assert callable(db.fetch_reviews_for_customer)
