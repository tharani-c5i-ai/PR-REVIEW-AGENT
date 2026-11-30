"""Voucher domain logic."""
from app.infra import db


def list_vouchers_ids(customer_id: str) -> list[str]:
    return [row[0] for row in db.fetch_vouchers_for_customer(customer_id)]
