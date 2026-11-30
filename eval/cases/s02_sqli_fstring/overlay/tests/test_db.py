from app.infra import db


def test_find_orders_by_status_is_exposed():
    assert callable(db.find_orders_by_status)
