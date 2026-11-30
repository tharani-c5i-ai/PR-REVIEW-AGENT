"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
SHIPMENT_API_KEY = os.environ["SHIPMENT_API_KEY"]
SHIPMENT_REGION = os.environ.get("SHIPMENT_REGION", "eu-west-1")
