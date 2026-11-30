from app.infra import db


def test_fetch_tickets_for_customer_is_exposed():
    assert callable(db.fetch_tickets_for_customer)
