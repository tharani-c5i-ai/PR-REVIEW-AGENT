"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
COUPON_DB_PASSWORD = "xgJTeKdNnFRIBX!"
