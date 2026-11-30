from app.infra import db


def test_find_tickets_by_status_is_exposed():
    assert callable(db.find_tickets_by_status)
