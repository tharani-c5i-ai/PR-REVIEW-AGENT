"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
STRIPE_API_KEY = os.environ["STRIPE_API_KEY"]
