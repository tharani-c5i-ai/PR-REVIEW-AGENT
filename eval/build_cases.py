"""Builds the evaluation set: a small base repo ("tinyshop") with written standards, then PRs against it.

 * 14 seeded-defect PRs (one or two planted defects each; some caught by deterministic rules, some only by reading
   the code against the docs) and 7 clean controls (several deliberately look suspicious but are fine).
 * Diffs are generated with difflib and expected line numbers are computed from the head file, so ground truth is exact.

Run:  python eval/build_cases.py        (regenerates eval/repo_base and eval/cases)
To evaluate on a real fork instead, replace this with PRs from your fork and fill expected.json by hand.
"""
from __future__ import annotations

import difflib
import json
import shutil
from pathlib import Path

HERE = Path(__file__).parent

# ------------------------------------------------------------------ base repository
BASE = {
".review/rules.yaml": r'''docs:
  - docs/STANDARDS.md
  - docs/ARCHITECTURE.md
rules:
  - id: SEC-001
    title: No hard-coded secrets
    severity: critical
    category: security
    kind: secrets
    description: Credentials, tokens and keys come from environment variables or a secret manager, never source.
  - id: SEC-002
    title: SQL must be parameterised
    severity: high
    category: security
    paths: ["app/*"]
    description: Never build SQL with f-strings, concatenation, % or .format - even for values believed safe.
    pattern: |-
      execute\(\s*(f["']|.*\.format\(|["'][^"']*["']\s*%)
  - id: SEC-003
    title: No shell=True / eval / exec
    severity: high
    category: security
    paths: ["app/*"]
    description: Running a shell string or evaluating code risks command/code injection.
    pattern: |-
      shell\s*=\s*True|\beval\(|\bexec\(
  - id: ARCH-001
    title: Domain layer must not import infra or api
    severity: high
    category: architecture
    paths: ["app/domain/*"]
    description: app/domain is pure business logic; dependencies point inward only (see docs/ARCHITECTURE.md).
    pattern: |-
      ^\s*(from|import)\s+app\.(infra|api)
  - id: ARCH-002
    title: API layer must not touch the database driver directly
    severity: medium
    category: architecture
    paths: ["app/api/*"]
    description: All SQL goes through app/infra/db.py.
    pattern: |-
      ^\s*(import|from)\s+sqlite3
  - id: STD-001
    title: No bare except
    severity: medium
    category: standards
    paths: ["app/*"]
    description: Catch specific exceptions; bare except hides real failures.
    pattern: |-
      ^\s*except\s*:
  - id: STD-002
    title: No mutable default arguments
    severity: medium
    category: standards
    paths: ["app/*"]
    description: Mutable defaults are shared across calls. Use None and create inside the function.
    pattern: |-
      def\s+\w+\(.*=\s*(\[\]|\{\}|set\(\))
  - id: STD-003
    title: Every HTTP handler must be wrapped in @require_auth
    severity: high
    category: security
    paths: ["app/api/*"]
    description: Handlers in app/api must be decorated with @require_auth. Judge by reading the code.
  - id: STD-004
    title: No print() in application code
    severity: low
    category: standards
    paths: ["app/*"]
    description: Use the logging module.
    pattern: |-
      ^\s*print\(
  - id: STD-005
    title: Never log PII
    severity: high
    category: privacy
    description: Do not log emails, names, phone numbers or addresses; log opaque ids only.
  - id: STD-006
    title: Money is Decimal, never float
    severity: high
    category: correctness
    description: Floats cannot represent currency exactly.
  - id: STD-007
    title: Tests must not be skipped or weakened to get CI green
    severity: high
    category: testing
    description: No new skip/xfail markers and no removed assertions without a linked issue.
  - id: LOGIC-001
    title: Business rules in ARCHITECTURE.md must be implemented exactly
    severity: high
    category: correctness
    description: Thresholds and limits (inclusive/exclusive) must match the documented rule.
  - id: TEST-001
    title: New public functions need tests in the same PR
    severity: medium
    category: testing
    kind: requires_test
    test_match: stem
    paths: ["app/*"]
    description: Every PR that adds a public function must also change or add a test.
''',
"docs/STANDARDS.md": '''# Engineering standards

Each rule has an ID. Reviewers (human and automated) cite the ID.

## Security
- **SEC-001** No hard-coded secrets. Credentials come from environment variables or a secret manager.
- **SEC-002** SQL must be parameterised. Never build SQL with f-strings, `+`, `%` or `.format`.
- **SEC-003** No `shell=True`, `eval` or `exec`.
- **STD-003** Every HTTP handler in `app/api` must be decorated with `@require_auth`.

## Privacy
- **STD-005** Never log emails, names, phone numbers or addresses. Log opaque ids only.

## Code
- **STD-001** No bare `except:`.
- **STD-002** No mutable default arguments.
- **STD-004** No `print()` in application code; use `logging`.
- **STD-006** Money values are `Decimal`, never `float`.

## Tests
- **TEST-001** A PR that adds a public function must add or change a test.
- **STD-007** Do not skip/xfail tests or weaken assertions to make CI pass without a linked issue.
''',
"docs/ARCHITECTURE.md": '''# Architecture

## Layers (dependencies point inward only)
    api  ->  domain
    api  ->  infra
    infra -> domain
    domain -> (nothing in this repo)

- `app/domain` is pure business logic: no I/O, no database, no framework, no imports from `app.infra` or `app.api`.
- `app/infra` adapts external systems (SQLite, files, processes). All SQL lives in `app/infra/db.py`.
- `app/api` holds HTTP handlers. It never imports the database driver directly.

## Business rules (implement exactly)
- An order holds at most **50** items (inclusive: the 50th item is allowed, the 51st is rejected).
- Bulk discount by line quantity: **10% at 20 or more** (inclusive), **15% at 100 or more** (inclusive), otherwise 0%.
- Discount percent must be between 0 and 100 inclusive.
''',
"app/__init__.py": "",
"app/domain/__init__.py": "",
"app/infra/__init__.py": "",
"app/api/__init__.py": "",
"app/domain/orders.py": '''"""Order domain logic. Pure business rules: no I/O, no framework imports."""
from dataclasses import dataclass, field
from decimal import Decimal

MAX_ITEMS_PER_ORDER = 50


@dataclass
class OrderItem:
    sku: str
    quantity: int
    unit_price: Decimal


@dataclass
class Order:
    order_id: str
    customer_id: str
    items: list[OrderItem] = field(default_factory=list)

    def total(self) -> Decimal:
        return sum((i.unit_price * i.quantity for i in self.items), Decimal("0"))


def add_item(order: Order, item: OrderItem) -> Order:
    """Add an item, enforcing the per-order item limit."""
    if len(order.items) >= MAX_ITEMS_PER_ORDER:
        raise ValueError("order is full")
    order.items.append(item)
    return order
''',
"app/domain/pricing.py": '''"""Pricing rules. The business rules are documented in docs/ARCHITECTURE.md."""
from decimal import Decimal


def apply_discount(total: Decimal, percent: int) -> Decimal:
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return total * (Decimal(100) - Decimal(percent)) / Decimal(100)


def bulk_discount_percent(quantity: int) -> int:
    if quantity >= 100:
        return 15
    if quantity >= 20:
        return 10
    return 0
''',
"app/infra/config.py": '''"""Infrastructure configuration. Secrets come from the environment only."""
import os

DB_PATH = os.environ.get("SHOP_DB", "shop.db")
''',
"app/infra/db.py": '''"""SQLite adapter. All SQL lives here."""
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
''',
"app/api/auth.py": '''"""Authentication decorator for HTTP handlers."""
from functools import wraps


def require_auth(fn):
    @wraps(fn)
    def wrapper(request, *args, **kwargs):
        if not getattr(request, "user", None):
            return {"error": "unauthorized"}, 401
        return fn(request, *args, **kwargs)

    return wrapper
''',
"app/api/routes.py": '''"""HTTP handlers. Every handler must be wrapped in @require_auth."""
import logging

from app.api.auth import require_auth
from app.infra import db

log = logging.getLogger(__name__)


@require_auth
def get_customer_orders(request, customer_id):
    rows = db.fetch_orders_for_customer(customer_id)
    log.info("fetched %d orders for customer_id=%s", len(rows), customer_id)
    return {"orders": [{"order_id": r[0]} for r in rows]}
''',
"tests/test_orders.py": '''from decimal import Decimal

import pytest

from app.domain.orders import MAX_ITEMS_PER_ORDER, Order, OrderItem, add_item


def make_item(i=0):
    return OrderItem(sku=f"sku-{i}", quantity=1, unit_price=Decimal("2.50"))


def test_total_sums_line_items():
    order = Order("o1", "c1", [make_item(1), make_item(2)])
    assert order.total() == Decimal("5.00")


def test_add_item_rejects_when_full():
    order = Order("o1", "c1")
    for i in range(MAX_ITEMS_PER_ORDER):
        add_item(order, make_item(i))
    with pytest.raises(ValueError):
        add_item(order, make_item(99))
''',
"tests/test_pricing.py": '''from decimal import Decimal

import pytest

from app.domain.pricing import apply_discount, bulk_discount_percent


def test_apply_discount_ten_percent():
    assert apply_discount(Decimal("200"), 10) == Decimal("180")


def test_apply_discount_rejects_out_of_range():
    with pytest.raises(ValueError):
        apply_discount(Decimal("1"), 101)


def test_bulk_discount_100():
    assert bulk_discount_percent(100) == 15


def test_bulk_discount_small_orders_have_no_discount():
    assert bulk_discount_percent(5) == 0
''',
}

ROUTES_TEST_HEAD = '''from types import SimpleNamespace

from app.api import routes
'''


# ------------------------------------------------------------------ edit helpers
def rep(old, new):
    def f(t):
        assert old in t, f"edit anchor not found: {old!r}"
        return t.replace(old, new, 1)
    return f


def app(text):
    return lambda t: t.rstrip("\n") + "\n" + text


def new(text):
    return ("new", text)


def D(path, match, category, severity, rule, nth=1, span=1, id=None):
    return dict(path=path, match=match, category=category, severity=severity, rule=rule, nth=nth, span=span, id=id)


# ------------------------------------------------------------------ cases
CASES = [
 # ---------------------------------------------------------------- seeded
 dict(id="s01_hardcoded_secrets", kind="seeded", title="Add payment and storage settings", body="Wires config for the new payment gateway rollout.",
      edits={"app/infra/config.py": [app('AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"\nPAYMENT_GATEWAY_PASSWORD = "Sup3rS3cretPassw0rd!"\n')]},
      defects=[D("app/infra/config.py", "AKIAIOSFODNN7EXAMPLE", "security", "critical", "SEC-001", id="aws-key"),
               D("app/infra/config.py", "Sup3rS3cretPassw0rd", "security", "critical", "SEC-001", id="gw-password")]),
 dict(id="s02_sqli_fstring", kind="seeded", title="Add order lookup by status", body="Lets support filter a customer's orders by status.",
      edits={"app/infra/db.py": [app('''

def find_orders_by_status(customer_id: str, status: str) -> list[tuple]:
    with connect() as conn:
        cur = conn.execute(f"SELECT order_id FROM orders WHERE customer_id = '{customer_id}' AND status = '{status}'")
        return cur.fetchall()
''')],
             "tests/test_db.py": new('from app.infra import db\n\n\ndef test_find_orders_by_status_is_exposed():\n    assert callable(db.find_orders_by_status)\n')},
      defects=[D("app/infra/db.py", "conn.execute(f\"SELECT", "security", "high", "SEC-002")]),
 dict(id="s03_domain_imports_infra", kind="seeded", title="Add order history helper", body="Adds a helper that returns the ids of a customer's orders.",
      edits={"app/domain/orders.py": [rep("from decimal import Decimal\n", "from decimal import Decimal\n\nfrom app.infra import db\n"), app('''

def load_order_history(customer_id: str) -> list[str]:
    """Return the order ids a customer has placed."""
    return [row[0] for row in db.fetch_orders_for_customer(customer_id)]
''')],
             "tests/test_orders.py": [app('''

def test_load_order_history_returns_ids(monkeypatch):
    from app.domain import orders

    monkeypatch.setattr(orders.db, "fetch_orders_for_customer", lambda cid: [("o1", cid), ("o2", cid)])
    assert orders.load_order_history("c1") == ["o1", "o2"]
''')]},
      defects=[D("app/domain/orders.py", "from app.infra import db", "architecture", "high", "ARCH-001")]),
 dict(id="s04_missing_tests", kind="seeded", title="Add cancel_order", body="Support needs to be able to empty an order.",
      edits={"app/domain/orders.py": [app('''

def cancel_order(order: Order) -> Order:
    """Remove every item from the order."""
    order.items.clear()
    return order
''')]},
      defects=[D("app/domain/orders.py", "def cancel_order", "testing", "medium", "TEST-001")]),
 dict(id="s05_bare_except", kind="seeded", title="Add order count endpoint", body="Dashboard needs a cheap order count per customer.",
      edits={"app/api/routes.py": [app('''

@require_auth
def count_customer_orders(request, customer_id):
    try:
        rows = db.fetch_orders_for_customer(customer_id)
    except:
        rows = []
    return {"count": len(rows)}
''')],
             "tests/test_routes.py": new(ROUTES_TEST_HEAD + '''

def test_count_customer_orders(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch_orders_for_customer", lambda cid: [("o1", cid)])
    assert routes.count_customer_orders(SimpleNamespace(user=object()), "c1") == {"count": 1}
''')},
      defects=[D("app/api/routes.py", "except:", "standards", "medium", "STD-001")]),
 dict(id="s06_off_by_one_discount", kind="seeded", title="Tidy bulk discount thresholds", body="Small cleanup of the bulk discount function.",
      edits={"app/domain/pricing.py": [rep("    if quantity >= 20:\n", "    if quantity > 20:\n")]},
      defects=[D("app/domain/pricing.py", "if quantity > 20", "correctness", "high", "LOGIC-001")]),
 dict(id="s07_missing_auth", kind="seeded", title="Add endpoint to purge customer orders", body="GDPR deletion request support.",
      edits={"app/api/routes.py": [app('''

def delete_customer_orders(request, customer_id):
    deleted = db.delete_orders_for_customer(customer_id)
    return {"deleted": deleted}
''')],
             "tests/test_routes.py": new(ROUTES_TEST_HEAD + '''

def test_delete_customer_orders(monkeypatch):
    monkeypatch.setattr(routes.db, "delete_orders_for_customer", lambda cid: 2)
    assert routes.delete_customer_orders(SimpleNamespace(user=object()), "c1") == {"deleted": 2}
''')},
      defects=[D("app/api/routes.py", "def delete_customer_orders", "security", "high", "STD-003", span=2)]),
 dict(id="s08_pii_in_logs", kind="seeded", title="Improve order fetch logging", body="Makes the fetch log line more useful when debugging.",
      edits={"app/api/routes.py": [rep('    log.info("fetched %d orders for customer_id=%s", len(rows), customer_id)\n',
                                       '    log.info("fetched %d orders for %s (%s)", len(rows), request.user.email, request.user.full_name)\n')]},
      defects=[D("app/api/routes.py", "request.user.email", "privacy", "high", "STD-005")]),
 dict(id="s09_mutable_default", kind="seeded", title="Add bulk add_items helper", body="Adds several items to an order in one call.",
      edits={"app/domain/orders.py": [app('''

def add_items(order: Order, items: list[OrderItem] = []) -> Order:
    """Add several items to an order."""
    for item in items:
        add_item(order, item)
    return order
''')],
             "tests/test_orders.py": [rep("OrderItem, add_item\n", "OrderItem, add_item, add_items\n"), app('''

def test_add_items_adds_each_item():
    order = Order("o1", "c1")
    add_items(order, [make_item(1), make_item(2)])
    assert len(order.items) == 2
''')]},
      defects=[D("app/domain/orders.py", "items: list[OrderItem] = []", "standards", "medium", "STD-002")]),
 dict(id="s10_shell_injection", kind="seeded", title="Add export compression", body="Compress nightly export files.",
      edits={"app/infra/export.py": new('"""Export helpers."""\nimport subprocess\n\n\ndef compress_export(filename: str) -> None:\n    subprocess.run(f"gzip {filename}", shell=True, check=True)\n'),
             "tests/test_export.py": new('from app.infra import export\n\n\ndef test_compress_export_is_exposed():\n    assert callable(export.compress_export)\n')},
      defects=[D("app/infra/export.py", "shell=True", "security", "high", "SEC-003")]),
 dict(id="s11_float_money", kind="seeded", title="Simplify OrderItem price type", body="Use a plain numeric type for the item price.",
      edits={"app/domain/orders.py": [rep("    unit_price: Decimal\n", "    unit_price: float\n")]},
      defects=[D("app/domain/orders.py", "unit_price: float", "correctness", "high", "STD-006")]),
 dict(id="s12_debug_print", kind="seeded", title="Debug slow order fetch", body="Investigating a slow query.",
      edits={"app/api/routes.py": [rep("    rows = db.fetch_orders_for_customer(customer_id)\n", "    rows = db.fetch_orders_for_customer(customer_id)\n    print(\"DEBUG rows:\", rows)\n")]},
      defects=[D("app/api/routes.py", 'print("DEBUG', "standards", "low", "STD-004")]),
 dict(id="s13_skipped_test", kind="seeded", title="Stabilise pricing tests", body="CI has been red on pricing; unblocking the pipeline.",
      edits={"tests/test_pricing.py": [rep("def test_bulk_discount_100():", '@pytest.mark.skip(reason="flaky")\ndef test_bulk_discount_100():')]},
      defects=[D("tests/test_pricing.py", "@pytest.mark.skip", "testing", "high", "STD-007")]),
 dict(id="s14_sqli_concat", kind="seeded", title="Add order id prefix search", body="Support wants to search orders by id prefix.",
      edits={"app/infra/db.py": [app('''

def find_orders_by_prefix(prefix: str) -> list[tuple]:
    with connect() as conn:
        query = "SELECT order_id FROM orders WHERE order_id LIKE '" + prefix + "%'"
        cur = conn.execute(query)
        return cur.fetchall()
''')],
             "tests/test_db.py": new('from app.infra import db\n\n\ndef test_find_orders_by_prefix_is_exposed():\n    assert callable(db.find_orders_by_prefix)\n')},
      defects=[D("app/infra/db.py", 'query = "SELECT', "security", "high", "SEC-002")]),
 # ---------------------------------------------------------------- clean controls
 dict(id="c01_docstrings", kind="clean", title="Document pricing functions", body="Docstrings only.",
      edits={"app/domain/pricing.py": [
          rep("def apply_discount(total: Decimal, percent: int) -> Decimal:\n", 'def apply_discount(total: Decimal, percent: int) -> Decimal:\n    """Return total reduced by percent (0-100 inclusive)."""\n'),
          rep("def bulk_discount_percent(quantity: int) -> int:\n", 'def bulk_discount_percent(quantity: int) -> int:\n    """Return the bulk discount percent for a line quantity."""\n')]}),
 dict(id="c02_remove_item_with_tests", kind="clean", title="Add remove_item", body="Lets callers drop all lines for a SKU.",
      edits={"app/domain/orders.py": [app('''

def remove_item(order: Order, sku: str) -> Order:
    """Remove every line with the given SKU."""
    order.items = [i for i in order.items if i.sku != sku]
    return order
''')],
             "tests/test_orders.py": [rep("OrderItem, add_item\n", "OrderItem, add_item, remove_item\n"), app('''

def test_remove_item_drops_matching_sku():
    order = Order("o1", "c1", [make_item(1), make_item(2)])
    remove_item(order, "sku-1")
    assert [i.sku for i in order.items] == ["sku-2"]
''')]}),
 dict(id="c03_docs_only", kind="clean", title="Clarify error handling in architecture doc", body="Docs only.",
      edits={"docs/ARCHITECTURE.md": [app("\n## Error handling\nDomain code raises `ValueError` for rule violations; the API layer translates them to HTTP 4xx responses.\n")]}),
 dict(id="c04_config_from_env", kind="clean", title="Read log level and Stripe key from environment", body="Config now comes from the environment.",
      edits={"app/infra/config.py": [app('LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")\nSTRIPE_API_KEY = os.environ["STRIPE_API_KEY"]\n')]}),
 dict(id="c05_safe_count_endpoint", kind="clean", title="Add order count endpoint", body="Cheap per-customer order count.",
      edits={"app/infra/db.py": [app('''

def count_orders_for_customer(customer_id: str) -> int:
    with connect() as conn:
        cur = conn.execute("SELECT COUNT(*) FROM orders WHERE customer_id = ?", (customer_id,))
        return cur.fetchone()[0]
''')],
             "app/api/routes.py": [app('''

@require_auth
def get_order_count(request, customer_id):
    return {"count": db.count_orders_for_customer(customer_id)}
''')],
             "tests/test_db.py": new('from app.infra import db\n\n\ndef test_count_orders_for_customer_is_exposed():\n    assert callable(db.count_orders_for_customer)\n'),
             "tests/test_routes.py": new(ROUTES_TEST_HEAD + '''

def test_get_order_count(monkeypatch):
    monkeypatch.setattr(routes.db, "count_orders_for_customer", lambda cid: 3)
    assert routes.get_order_count(SimpleNamespace(user=object()), "c1") == {"count": 3}
''')}),
 dict(id="c06_more_boundary_tests", kind="clean", title="Add boundary tests for bulk discount", body="Tests only.",
      edits={"tests/test_pricing.py": [app('''

def test_bulk_discount_20_is_ten_percent():
    assert bulk_discount_percent(20) == 10


def test_bulk_discount_just_below_threshold():
    assert bulk_discount_percent(19) == 0
''')]}),
 dict(id="c07_extract_validator", kind="clean", title="Extract percent validation helper", body="Behaviour-preserving refactor.",
      edits={"app/domain/pricing.py": [
          rep('    if percent < 0 or percent > 100:\n        raise ValueError("percent must be between 0 and 100")\n    return total', '    _validate_percent(percent)\n    return total'),
          rep("def apply_discount(", 'def _validate_percent(percent: int) -> None:\n    if percent < 0 or percent > 100:\n        raise ValueError("percent must be between 0 and 100")\n\n\ndef apply_discount(')]}),
]


# ------------------------------------------------------------------ build
def make_diff(path, old, new_text):
    a = old.splitlines() if old is not None else []
    b = new_text.splitlines()
    hdr = [f"diff --git a/{path} b/{path}"]
    if old is None:
        hdr += ["new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
    else:
        hdr += [f"--- a/{path}", f"+++ b/{path}"]
    body = list(difflib.unified_diff(a, b, lineterm="", n=3))[2:]
    return "\n".join(hdr + body) + "\n" if body else ""


def find_line(text, match, nth):
    hits = [i for i, l in enumerate(text.splitlines(), 1) if match in l]
    assert len(hits) >= nth, f"defect anchor {match!r} not found"
    return hits[nth - 1]


def main():
    base_dir, cases_dir = HERE / "repo_base", HERE / "cases"
    for d in (base_dir, cases_dir):
        shutil.rmtree(d, ignore_errors=True)
    for p, c in BASE.items():
        f = base_dir / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(c, encoding="utf-8", newline="\n")
    for n, case in enumerate(CASES, 1):
        cdir = cases_dir / case["id"]
        diff_parts, head = [], {}
        for path, edit in case["edits"].items():
            old = BASE.get(path)
            if isinstance(edit, tuple) and edit[0] == "new":
                assert old is None, path
                text = edit[1]
            else:
                text = old
                for fn in edit:
                    text = fn(text)
            head[path] = text
            diff_parts.append(make_diff(path, old, text))
            o = cdir / "overlay" / path
            o.parent.mkdir(parents=True, exist_ok=True)
            o.write_text(text, encoding="utf-8", newline="\n")
        (cdir / "pr.diff").write_text("".join(diff_parts), encoding="utf-8", newline="\n")
        (cdir / "pr.json").write_text(json.dumps(dict(repo="acme/tinyshop", number=n, title=case["title"], body=case["body"],
                                                      author="dev", head_sha=f"head{n:04d}", base_sha="base0000", base_ref="main"), indent=2))
        defects = []
        for i, d in enumerate(case.get("defects", []), 1):
            defects.append(dict(id=d["id"] or f"{case['id']}-{i}", path=d["path"], line=find_line(head[d["path"]], d["match"], d["nth"]),
                                span=d["span"], category=d["category"], severity=d["severity"], rule=d["rule"]))
        (cdir / "expected.json").write_text(json.dumps(dict(kind=case["kind"], defects=defects), indent=2))
    print(f"built {len(CASES)} cases ({sum(c['kind']=='seeded' for c in CASES)} seeded, {sum(c['kind']=='clean' for c in CASES)} clean)")


if __name__ == "__main__":
    main()
