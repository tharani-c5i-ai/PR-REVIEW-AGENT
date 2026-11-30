"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
VOUCHER_API_KEY = os.environ["VOUCHER_API_KEY"]
VOUCHER_REGION = os.environ.get("VOUCHER_REGION", "eu-west-1")
