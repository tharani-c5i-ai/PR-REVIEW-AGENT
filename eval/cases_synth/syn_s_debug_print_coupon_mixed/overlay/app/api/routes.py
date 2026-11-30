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
def show_coupons(request, customer_id):
    rows = db.fetch_coupons_for_customer(customer_id)
    print("DEBUG", rows)
    return {"rows": len(rows)}


@require_auth
def parse_refunds(request, customer_id):
    try:
        limit = int(request.args.get("limit", "10"))
    except ValueError as exc:
        log.warning("bad limit for customer_id=%s: %s", customer_id, exc)
        limit = 10
    rows = db.fetch_refunds_for_customer(customer_id)
    return {"refunds": rows[:limit]}
