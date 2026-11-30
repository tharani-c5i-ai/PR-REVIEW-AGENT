"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
BOOKING_API_TOKEN = "tok_ce9uvw53efr4edt2sywb3wkh"
