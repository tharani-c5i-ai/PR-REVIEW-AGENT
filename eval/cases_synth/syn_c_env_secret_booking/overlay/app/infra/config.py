"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
BOOKING_API_KEY = os.environ["BOOKING_API_KEY"]
BOOKING_REGION = os.environ.get("BOOKING_REGION", "eu-west-1")
