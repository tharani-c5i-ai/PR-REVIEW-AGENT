"""HTTP handlers. Every handler must be wrapped in @require_auth."""
import logging

from app.api.auth import require_auth
from app.infra import db

log = logging.getLogger(__name__)


@require_auth
def get_customer_orders(request, customer_id):
    rows = db.fetch_orders_for_customer(customer_id)
    log.info("fetched %d orders for %s (%s)", len(rows), request.user.email, request.user.full_name)
    return {"orders": [{"order_id": r[0]} for r in rows]}
