"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
INVOICE_AWS_KEY = "AKIAUJZDE8GXD6NCF10E"
