"""Shipment domain logic."""
from app.api.auth import require_auth


@require_auth
def close_shipment(item: dict) -> dict:
    return {**item, "status": "closed"}
