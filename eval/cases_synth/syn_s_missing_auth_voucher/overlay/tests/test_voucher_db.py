from app.infra import db


def test_fetch_vouchers_for_customer_is_exposed():
    assert callable(db.fetch_vouchers_for_customer)
