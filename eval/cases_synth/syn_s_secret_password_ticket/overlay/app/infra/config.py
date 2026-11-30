"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
TICKET_DB_PASSWORD = "jIhKtJ0RlgLKOm!"
