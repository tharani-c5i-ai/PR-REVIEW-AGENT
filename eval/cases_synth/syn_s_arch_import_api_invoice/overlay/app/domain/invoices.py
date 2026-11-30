"""Invoice domain logic."""
from app.api.auth import require_auth


@require_auth
def close_invoice(item: dict) -> dict:
    return {**item, "status": "closed"}
