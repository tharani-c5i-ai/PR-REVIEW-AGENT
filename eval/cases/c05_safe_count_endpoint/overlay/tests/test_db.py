from app.infra import db


def test_count_orders_for_customer_is_exposed():
    assert callable(db.count_orders_for_customer)
