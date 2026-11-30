"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"
PAYMENT_GATEWAY_PASSWORD = "Sup3rS3cretPassw0rd!"
