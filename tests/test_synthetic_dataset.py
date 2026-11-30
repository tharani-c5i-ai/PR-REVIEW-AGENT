"""Regression guard: the deterministic layer (no model) must keep its floor on the synthetic dataset.
Fails if someone breaks a static rule, the citation verifier, or makes clean controls noisy."""
from pathlib import Path

import pytest

from pr_reviewer.backend import NullBackend
from pr_reviewer.config import Settings
from pr_reviewer.evaluation import run_eval

ROOT = Path(__file__).resolve().parents[1]
CASES, BASE = ROOT / "eval" / "cases_synth", ROOT / "eval" / "repo_base"
pytestmark = pytest.mark.skipif(not CASES.exists(), reason="run `python eval/synth_cases.py` first")


@pytest.fixture(scope="module")
def report():
    return run_eval(CASES, BASE, NullBackend(), Settings())


def test_dataset_shape(report):
    a = report["aggregate"]
    assert a["cases"]["seeded"] >= 40 and a["cases"]["clean"] >= 20


def test_no_false_findings_on_clean_controls(report):
    assert report["aggregate"]["false_finding_rate_clean"] == 0.0


def test_deterministic_rules_are_fully_detected(report):
    by_rule = report["aggregate"]["detection_by_rule"]
    for rule in ("SEC-001", "SEC-003", "ARCH-001", "STD-001", "STD-002", "STD-004", "TEST-001"):
        assert by_rule[rule]["found"] == by_rule[rule]["total"], rule


def test_citations_are_exact_and_no_unexpected_findings(report):
    a = report["aggregate"]
    assert a["citation_accuracy_posted"] == 1.0 and a["location_accuracy"] == 1.0 and a["precision_seeded"] == 1.0


def test_semantic_defects_are_left_for_the_model(report):
    """Documents the gap the LLM layer must close (these need reading code against the docs)."""
    by_rule = report["aggregate"]["detection_by_rule"]
    for rule in ("LOGIC-001", "STD-003", "STD-005", "STD-006", "STD-007"):
        assert by_rule[rule]["found"] == 0, f"{rule} is now caught deterministically - update this test"
