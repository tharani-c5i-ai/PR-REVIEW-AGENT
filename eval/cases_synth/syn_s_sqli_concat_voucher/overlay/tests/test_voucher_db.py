from app.infra import db


def test_find_vouchers_by_status_is_exposed():
    assert callable(db.find_vouchers_by_status)
