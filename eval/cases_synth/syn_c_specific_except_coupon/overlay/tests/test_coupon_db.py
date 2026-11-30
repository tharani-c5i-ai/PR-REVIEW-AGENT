from app.infra import db


def test_fetch_coupons_for_customer_is_exposed():
    assert callable(db.fetch_coupons_for_customer)
