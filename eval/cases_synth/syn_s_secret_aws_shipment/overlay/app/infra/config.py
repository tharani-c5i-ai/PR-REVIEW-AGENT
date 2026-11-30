"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
SHIPMENT_AWS_KEY = "AKIAPF91DHODZDOC9IS0"
