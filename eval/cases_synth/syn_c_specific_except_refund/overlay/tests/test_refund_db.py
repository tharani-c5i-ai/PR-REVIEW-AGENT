from app.infra import db


def test_fetch_refunds_for_customer_is_exposed():
    assert callable(db.fetch_refunds_for_customer)
