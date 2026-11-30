from app.infra import db


def test_find_orders_by_prefix_is_exposed():
    assert callable(db.find_orders_by_prefix)
