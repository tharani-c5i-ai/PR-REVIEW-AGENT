"""Review domain logic."""
from app.infra import db


def list_reviews_ids(customer_id: str) -> list[str]:
    return [row[0] for row in db.fetch_reviews_for_customer(customer_id)]
