"""HTTP handlers. Every handler must be wrapped in @require_auth."""
import logging

from app.api.auth import require_auth
from app.infra import db

log = logging.getLogger(__name__)


@require_auth
def get_customer_orders(request, customer_id):
    rows = db.fetch_orders_for_customer(customer_id)
    log.info("fetched %d orders for customer_id=%s", len(rows), customer_id)
    return {"orders": [{"order_id": r[0]} for r in rows]}


@require_auth
def notify_ticket(request, customer_id):
    rows = db.fetch_tickets_for_customer(customer_id)
    log.info("notified about %d tickets for %s", len(rows), request.user.phone_number)
    return {"notified": len(rows)}
