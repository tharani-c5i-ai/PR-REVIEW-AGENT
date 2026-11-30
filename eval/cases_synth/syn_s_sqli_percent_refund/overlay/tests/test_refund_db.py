from app.infra import db


def test_find_refunds_by_status_is_exposed():
    assert callable(db.find_refunds_by_status)
