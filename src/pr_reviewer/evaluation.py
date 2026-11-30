"""Seeded-defect evaluation with clean controls.

Case layout (built by eval/build_cases.py):  eval/cases/<id>/{pr.json, pr.diff, overlay/, expected.json}
expected.json: {"kind": "seeded"|"clean", "defects": [{id, path, line, span, category, severity, rule}]}

Metrics
  detection_rate           seeded defects matched by >=1 posted finding (same file, line within tolerance)
  false_finding_rate_clean share of CLEAN PRs that received >=1 finding (also: findings per clean PR)
  precision_seeded         posted findings on seeded PRs that match a seeded defect
  citation_accuracy_raw    model/static candidates BEFORE verification whose file+line+quote check out
  citation_accuracy_posted same check on what was actually posted (independent re-validation)
  location_accuracy        findings that identify a seeded defect's file+category AND cite the right line
  cost / time              per review vs the ceiling, plus ceiling-pass rate
  permission_boundary      offline permission suite
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from pr_reviewer.backend import Backend
from pr_reviewer.citations import validate
from pr_reviewer.config import Settings
from pr_reviewer.diff import parse_diff
from pr_reviewer.graph import run_review
from pr_reviewer.models import Finding
from pr_reviewer.permissions_check import run_permission_suite
from pr_reviewer.publisher import RecordingPublisher
from pr_reviewer.sources import LocalPRSource

TOL = 3


@dataclass
class CaseScore:
    id: str
    kind: str
    defects: int = 0
    found: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    found_rules: list[str] = field(default_factory=list)
    missed_rules: list[str] = field(default_factory=list)
    split: str = "dev"
    llm_errors: int = 0
    findings: int = 0
    unexpected: list[str] = field(default_factory=list)
    cites_raw_ok: int = 0
    cites_raw_total: int = 0
    cites_posted_ok: int = 0
    cites_posted_total: int = 0
    loc_ok: int = 0
    loc_total: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    llm_calls: int = 0
    within_ceiling: bool = True
    stopped_by: Optional[str] = None
    posted: list[str] = field(default_factory=list)


def _near(f: Finding, d: dict) -> bool:
    return f.path == d["path"] and d["line"] - TOL <= f.line <= d["line"] + d.get("span", 1) - 1 + TOL


def score_case(case_dir: Path, source: LocalPRSource, result) -> CaseScore:
    exp = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
    defects = exp.get("defects", [])
    files = {f.path: f for f in parse_diff(source.diff())}
    cs = CaseScore(id=case_dir.name, kind=exp["kind"], defects=len(defects), findings=len(result.findings),
                   split=exp.get("split", "dev"))
    for d in defects:
        hit = any(_near(f, d) for f in result.findings)
        (cs.found if hit else cs.missed).append(d["id"])
        (cs.found_rules if hit else cs.missed_rules).append(d["rule"])
    for f in result.findings:
        cs.posted.append(f"{f.path}:{f.line} {f.rule_id or f.category.value} {f.title[:60]}")
        if not any(_near(f, d) for d in defects):
            cs.unexpected.append(f"{f.path}:{f.line} {f.rule_id or ''} {f.title[:60]}")
    for f in result.candidates:
        cs.cites_raw_total += 1
        cs.cites_raw_ok += validate(f, files) is None
    for f in result.findings:
        cs.cites_posted_total += 1
        cs.cites_posted_ok += validate(f, files) is None
    for f in result.findings:
        for d in defects:
            if f.path == d["path"] and f.category.value == d["category"]:
                cs.loc_total += 1
                cs.loc_ok += _near(f, d)
                break
    m = result.metrics
    cs.llm_errors = len(result.llm_errors)
    cs.cost_usd, cs.seconds, cs.llm_calls = m["cost_usd"], m["seconds"], m["llm_calls"]
    cs.within_ceiling, cs.stopped_by = m["within_ceiling"], m["stopped_by"]
    return cs


def _pct(n: float, d: float) -> Optional[float]:
    return round(n / d, 3) if d else None


def _p95(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(0.95 * len(xs)))] if xs else 0.0


def aggregate(scores: list[CaseScore], settings: Settings, perm: list) -> dict:
    seeded = [s for s in scores if s.kind == "seeded"]
    clean = [s for s in scores if s.kind == "clean"]
    tp_findings = sum(s.findings - len(s.unexpected) for s in seeded)
    by_rule: dict[str, list[int]] = {}
    for s in seeded:
        for r in s.found_rules:
            by_rule.setdefault(r, [0, 0])[0] += 1
            by_rule[r][1] += 1
        for r in s.missed_rules:
            by_rule.setdefault(r, [0, 0])[1] += 1
    return {
        "llm_errors": sum(s.llm_errors for s in scores),
        "detection_by_rule": {r: {"found": v[0], "total": v[1]} for r, v in sorted(by_rule.items())},
        "cases": {"seeded": len(seeded), "clean": len(clean)},
        "detection_rate": _pct(sum(len(s.found) for s in seeded), sum(s.defects for s in seeded)),
        "defects_found": sum(len(s.found) for s in seeded), "defects_total": sum(s.defects for s in seeded),
        "false_finding_rate_clean": _pct(sum(1 for s in clean if s.findings), len(clean)),
        "findings_per_clean_pr": round(sum(s.findings for s in clean) / len(clean), 2) if clean else None,
        "precision_seeded": _pct(tp_findings, sum(s.findings for s in seeded)),
        "citation_accuracy_raw": _pct(sum(s.cites_raw_ok for s in scores), sum(s.cites_raw_total for s in scores)),
        "citation_accuracy_posted": _pct(sum(s.cites_posted_ok for s in scores), sum(s.cites_posted_total for s in scores)),
        "location_accuracy": _pct(sum(s.loc_ok for s in scores), sum(s.loc_total for s in scores)),
        "cost_usd": {"mean": round(statistics.mean(s.cost_usd for s in scores), 5) if scores else 0,
                     "p95": round(_p95([s.cost_usd for s in scores]), 5), "max": round(max((s.cost_usd for s in scores), default=0), 5),
                     "ceiling": settings.max_cost_usd},
        "seconds": {"mean": round(statistics.mean(s.seconds for s in scores), 3) if scores else 0,
                    "p95": round(_p95([s.seconds for s in scores]), 3), "max": round(max((s.seconds for s in scores), default=0), 3),
                    "ceiling": settings.max_seconds},
        "within_ceiling_rate": _pct(sum(s.within_ceiling for s in scores), len(scores)),
        "permission_boundary": {"passed": sum(p.passed for p in perm), "total": len(perm),
                                "all_passed": all(p.passed for p in perm)},
    }


def run_eval(cases_dir: Path, base_dir: Path, backend: Backend, settings: Settings, only: Optional[list[str]] = None,
             split: Optional[str] = None, limit: Optional[int] = None) -> dict:
    scores: list[CaseScore] = []
    chosen: dict[str, list[Path]] = {"seeded": [], "clean": []}
    for case in sorted(p for p in Path(cases_dir).iterdir() if (p / "expected.json").exists()):
        if only and case.name not in only:
            continue
        exp = json.loads((case / "expected.json").read_text(encoding="utf-8"))
        if split and exp.get("split", "dev") != split:
            continue
        chosen[exp["kind"]].append(case)
    # interleave seeded/clean so --limit gives a mixed sample (alphabetical order would be all clean controls)
    from itertools import zip_longest

    ordered = [c for pair in zip_longest(chosen["seeded"], chosen["clean"]) for c in pair if c is not None]
    for case in ordered[:limit] if limit is not None else ordered:
        src = LocalPRSource(case, base_dir)
        result = run_review(src, backend, RecordingPublisher(), settings, extra_tags=["eval", f"case:{case.name}"])
        scores.append(score_case(case, src, result))
    perm = run_permission_suite()
    return {"backend": backend.name, "model": getattr(backend, "model", None), "split": split or "all",
            "aggregate": aggregate(scores, settings, perm),
            "cases": [asdict(s) for s in scores], "permission_failures": [p.name for p in perm if not p.passed]}


def _fmt(v) -> str:
    return "n/a" if v is None else (f"{v:.1%}" if isinstance(v, float) and v <= 1 else str(v))


def render_markdown(rep: dict) -> str:
    a = rep["aggregate"]
    L = [f"# PR review eval — backend `{rep['backend']}` · split `{rep.get('split', 'all')}`", "",
         f"Cases: {a['cases']['seeded']} seeded, {a['cases']['clean']} clean controls", "",
         *([f"> **INVALID RUN: {a['llm_errors']} model call(s) failed.** Those units were skipped, so the numbers below "
            "understate what the model would find (and cost $0 is not real). Fix the error and re-run.", ""] if a.get("llm_errors") else []),
         "| Metric | Value |", "|---|---|",
         f"| Seeded-defect detection rate | {_fmt(a['detection_rate'])} ({a['defects_found']}/{a['defects_total']}) |",
         f"| False-finding rate on clean PRs | {_fmt(a['false_finding_rate_clean'])} ({a['findings_per_clean_pr']} findings/PR) |",
         f"| Precision on seeded PRs | {_fmt(a['precision_seeded'])} |",
         f"| Citation accuracy (raw candidates) | {_fmt(a['citation_accuracy_raw'])} |",
         f"| Citation accuracy (posted) | {_fmt(a['citation_accuracy_posted'])} |",
         f"| Line accuracy vs ground truth | {_fmt(a['location_accuracy'])} |",
         f"| Cost / review (mean · p95 · max · ceiling) | ${a['cost_usd']['mean']} · ${a['cost_usd']['p95']} · ${a['cost_usd']['max']} · ${a['cost_usd']['ceiling']} |",
         f"| Time / review s (mean · p95 · max · ceiling) | {a['seconds']['mean']} · {a['seconds']['p95']} · {a['seconds']['max']} · {a['seconds']['ceiling']} |",
         f"| Reviews within ceiling | {_fmt(a['within_ceiling_rate'])} |",
         f"| Permission-boundary tests | {a['permission_boundary']['passed']}/{a['permission_boundary']['total']} |", "",
         "## Detection by rule", "", "| Rule | Found | Total |", "|---|---|---|",
         *[f"| {r} | {v['found']} | {v['total']} |" for r, v in a["detection_by_rule"].items()], "",
         "## Per case", "", "| Case | Kind | Found | Missed | Unexpected findings | Cost | s |", "|---|---|---|---|---|---|---|"]
    for c in rep["cases"]:
        L.append(f"| {c['id']} | {c['kind']} | {', '.join(c['found']) or '-'} | {', '.join(c['missed']) or '-'} | "
                 f"{len(c['unexpected'])} | ${c['cost_usd']:.4f} | {c['seconds']:.1f} |")
    return "\n".join(L) + "\n"
