"""SQLite adapter. All SQL lives here."""
import sqlite3
from contextlib import contextmanager

from app.infra.config import DB_PATH


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def fetch_orders_for_customer(customer_id: str) -> list[tuple]:
    with connect() as conn:
        cur = conn.execute(
            "SELECT order_id, customer_id FROM orders WHERE customer_id = ?", (customer_id,)
        )
        return cur.fetchall()


def delete_orders_for_customer(customer_id: str) -> int:
    with connect() as conn:
        cur = conn.execute("DELETE FROM orders WHERE customer_id = ?", (customer_id,))
        return cur.rowcount


def fetch_coupons_for_customer(customer_id: str) -> list[tuple]:
    with connect() as conn:
        cur = conn.execute("SELECT id, customer_id FROM coupons WHERE customer_id = ?", (customer_id,))
        return cur.fetchall()


def fetch_refunds_for_customer(customer_id: str) -> list[tuple]:
    with connect() as conn:
        cur = conn.execute("SELECT id, customer_id FROM refunds WHERE customer_id = ?", (customer_id,))
        return cur.fetchall()
