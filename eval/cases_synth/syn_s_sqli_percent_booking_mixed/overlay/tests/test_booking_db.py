from app.infra import db


def test_find_bookings_by_status_is_exposed():
    assert callable(db.find_bookings_by_status)
