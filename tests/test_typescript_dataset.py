"""TypeScript / c5i_02 fork support: @/ alias context, CLAUDE.md as review input, and regression floors."""
from pathlib import Path

import pytest

from pr_reviewer.backend import NullBackend
from pr_reviewer.config import Settings
from pr_reviewer.context import build_contexts
from pr_reviewer.diff import parse_diff
from pr_reviewer.evaluation import run_eval
from pr_reviewer.rules import load_rules
from pr_reviewer.sources import LocalPRSource

ROOT = Path(__file__).resolve().parents[1]
CASES, BASE = ROOT / "eval" / "cases_ts", ROOT / "eval" / "ts_base"
pytestmark = pytest.mark.skipif(not CASES.exists(), reason="run `python eval/ts_cases.py` first")


def test_at_alias_imports_are_resolved_into_context():
    src = LocalPRSource(CASES / "ts_s01_bulk_create_unvalidated_status", BASE)
    files = parse_diff(src.diff())
    ctx = build_contexts(src, files, Settings())["app/api/issues/bulk/route.ts"]
    related = dict(ctx.related)
    assert "lib/store.ts" in related and "lib/types.ts" in related  # "@/lib/store", "@/lib/types"
    assert "class IssueStore" in related["lib/store.ts"] and "STATUSES" in related["lib/types.ts"]


def test_claude_md_and_architecture_doc_reach_the_rules():
    rs = load_rules(LocalPRSource(CASES / "ts_s01_bulk_create_unvalidated_status", BASE))
    assert "CLAUDE.md" in rs.docs and "docs/ARCHITECTURE.md" in rs.docs
    assert {"STATUS-001", "IMMUT-001", "DB-001", "REG-001"} <= {r.id for r in rs.rules}
    assert "STATUSES" in rs.render(20000)


@pytest.fixture(scope="module")
def report():
    return run_eval(CASES, BASE, NullBackend(), Settings())


def test_no_false_findings_on_clean_ts_controls(report):
    assert report["aggregate"]["false_finding_rate_clean"] == 0.0


def test_static_ts_rules_fully_detected(report):
    by = report["aggregate"]["detection_by_rule"]
    for r in ("SEC-001", "SEC-002", "DB-001", "DB-002", "ARCH-001"):
        assert by[r]["found"] == by[r]["total"], r


def test_semantic_ts_rules_are_left_to_the_model(report):
    by = report["aggregate"]["detection_by_rule"]
    for r in ("STATUS-001", "IMMUT-001", "REG-001", "DEP-001", "ARCH-002"):
        assert by[r]["found"] == 0, f"{r} now caught deterministically - update this test"
