import threading

from pr_reviewer.budget import Budget, Usage
from pr_reviewer.citations import resolve, validate
from pr_reviewer.diff import parse_diff
from pr_reviewer.models import Category, Finding, Severity
from pr_reviewer.static import redact_secrets

DIFF = """diff --git a/app/x.py b/app/x.py
--- a/app/x.py
+++ b/app/x.py
@@ -1,4 +1,6 @@
 import os
+import sqlite3

 def a():
-    return 1
+    q = "select " + os.environ["X"]
+    return q
"""


def F(line, evidence, **kw):
    return Finding(path="app/x.py", line=line, severity=Severity.high, category=Category.security,
                   title="t", explanation="e", evidence=evidence, **kw)


def test_parse_diff_line_numbers():
    (fd,) = parse_diff(DIFF)
    assert fd.path == "app/x.py"
    assert fd.added_lines == {2: "import sqlite3", 5: '    q = "select " + os.environ["X"]', 6: "    return q"}


def test_hunk_line_starting_with_dashes_is_not_a_header():
    d = "diff --git a/a.sql b/a.sql\n--- a/a.sql\n+++ b/a.sql\n@@ -1,2 +1,1 @@\n--- comment\n-x\n+y\n"
    # '--- comment' is a removed line '-- comment'; must not be parsed as a file header
    (fd,) = parse_diff(d.replace("-1,2 +1,1", "-1,2 +1,1"))
    assert fd.added_lines == {1: "y"}


def test_citation_valid_and_relocated():
    files = {f.path: f for f in parse_diff(DIFF)}
    assert validate(F(5, 'q = "select "'), files) is None
    r, why = resolve(F(4, "return q"), files)  # line 4 is context; evidence is at 6
    assert why is None and r.line == 6 and r.relocated


def test_citation_rejected_when_line_or_evidence_wrong():
    files = {f.path: f for f in parse_diff(DIFF)}
    assert validate(F(1, "import os"), files) == "line_not_changed"
    assert validate(F(2, "import nothing"), files) == "evidence_mismatch"
    assert resolve(F(2, "totally absent text"), files)[0] is None
    assert validate(Finding(path="zzz.py", line=1, severity=Severity.low, category=Category.standards, title="t",
                            explanation="e", evidence="x"), files) == "file_not_in_diff"


def test_budget_reserves_prevent_parallel_overshoot():
    b = Budget(max_cost_usd=0.05, max_seconds=60, max_calls=100, price_in_per_mtok=3, price_out_per_mtok=15)
    ok, denied = [], []

    def go():
        r, why = b.reserve(15_000, 2000)  # est = $0.045: one fits under $0.05, two do not
        (denied if why else ok).append(1)

    ts = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(ok) == 1 and len(denied) == 4
    assert b.stopped_by == "cost_ceiling"


def test_budget_time_and_call_ceilings():
    t = [0.0]
    b = Budget(10, 30, 2, 3, 15, clock=lambda: t[0])
    assert b.reserve(10, 10)[1] is None and b.reserve(10, 10)[1] is None
    assert b.reserve(10, 10)[1] == "call_ceiling"
    b2 = Budget(10, 30, 5, 3, 15, clock=lambda: t[0])
    t[0] = 31
    assert b2.reserve(10, 10)[1] == "time_ceiling"
    assert not b2.snapshot()["within_ceiling"]


def test_budget_settle_uses_actual_usage():
    b = Budget(1, 60, 5, 3, 15)
    r, _ = b.reserve(1000, 4000)
    b.settle(r, Usage(1_000_000, 0))
    assert abs(b.spent - 3.0) < 1e-9 and b.reserved == 0


def test_secrets_are_redacted_in_output():
    assert "EXAMPLE" not in redact_secrets('KEY = "AKIAIOSFODNN7EXAMPLE"')


def test_redaction_keeps_the_variable_name_and_hides_only_the_value():
    out = redact_secrets('export const CREDIT_BUREAU_API_TOKEN = "cb_8f3a9c1d2e7b4a6f9d0c1e5b";')
    assert out == 'export const CREDIT_BUREAU_API_TOKEN = "***REDACTED***";'
    assert redact_secrets("failed with sk-or-v1-0123456789abcdef0123") == "failed with sk-o***REDACTED***"
    assert "lsv2_pt_" not in redact_secrets("lsv2_pt_0123456789abcdef0123456789ab")
