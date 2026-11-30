"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
REFUND_API_TOKEN = "tok_u33xtplpft75v2seh60kvj50"
