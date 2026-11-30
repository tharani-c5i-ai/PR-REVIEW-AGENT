"""Run the seeded-defect eval as a LangSmith experiment (dataset + evaluators + per-case traces).

    set LANGSMITH_API_KEY=...  ANTHROPIC_API_KEY=...
    python eval/langsmith_eval.py --backend anthropic --prefix baseline-v1

Compare experiments in the LangSmith UI to see detection / false-finding / cost deltas between prompt or model changes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from langsmith import Client  # noqa: E402

from pr_reviewer.backend import AnthropicBackend, NullBackend, OpenRouterBackend  # noqa: E402
from pr_reviewer.citations import validate  # noqa: E402
from pr_reviewer.config import Settings  # noqa: E402
from pr_reviewer.diff import parse_diff  # noqa: E402
from pr_reviewer.graph import run_review  # noqa: E402
from pr_reviewer.models import Finding  # noqa: E402
from pr_reviewer.publisher import RecordingPublisher  # noqa: E402
from pr_reviewer.sources import LocalPRSource  # noqa: E402

CASES, BASE, TOL = ROOT / "eval" / "cases", ROOT / "eval" / "repo_base", 3


def _near(f: dict, d: dict) -> bool:
    return f["path"] == d["path"] and d["line"] - TOL <= f["line"] <= d["line"] + d.get("span", 1) - 1 + TOL


def ensure_dataset(client: Client, name: str):
    if client.has_dataset(dataset_name=name):
        return client.read_dataset(dataset_name=name)
    ds = client.create_dataset(name, description="PR review agent: seeded-defect PRs + clean controls")
    for case in sorted(p for p in CASES.iterdir() if (p / "expected.json").exists()):
        exp = json.loads((case / "expected.json").read_text())
        client.create_example(dataset_id=ds.id, inputs={"case_id": case.name},
                              outputs={**exp, "case_id": case.name}, metadata={"kind": exp["kind"]})
    return ds


def make_target(backend, settings):
    def target(inputs: dict) -> dict:
        src = LocalPRSource(CASES / inputs["case_id"], BASE)
        res = run_review(src, backend, RecordingPublisher(), settings, extra_tags=["langsmith-eval"])
        return {"findings": [f.model_dump(mode="json") for f in res.findings],
                "candidates": [f.model_dump(mode="json") for f in res.candidates], "metrics": res.metrics,
                "run_id": res.run_id}
    return target


def detection(outputs: dict, reference_outputs: dict) -> dict:
    ds = reference_outputs["defects"]
    if not ds:
        return {"key": "detection_rate", "score": None}
    hit = sum(any(_near(f, d) for f in outputs["findings"]) for d in ds)
    return {"key": "detection_rate", "score": hit / len(ds)}


def false_finding(outputs: dict, reference_outputs: dict) -> dict:
    if reference_outputs["kind"] != "clean":
        return {"key": "clean_pr_false_finding", "score": None}
    return {"key": "clean_pr_false_finding", "score": 1.0 if outputs["findings"] else 0.0}  # lower is better


def unexpected_findings(outputs: dict, reference_outputs: dict) -> dict:
    ds = reference_outputs["defects"]
    return {"key": "unexpected_findings", "score": float(sum(not any(_near(f, d) for d in ds) for f in outputs["findings"]))}


def citation_accuracy(outputs: dict, reference_outputs: dict) -> dict:
    files = {f.path: f for f in parse_diff((CASES / reference_outputs["case_id"] / "pr.diff").read_text())}
    cands = [Finding(**c) for c in outputs["candidates"]]
    if not cands:
        return {"key": "citation_accuracy_raw", "score": None}
    return {"key": "citation_accuracy_raw", "score": sum(validate(c, files) is None for c in cands) / len(cands)}


def within_ceiling(outputs: dict, reference_outputs: dict) -> dict:
    return {"key": "within_ceiling", "score": 1.0 if outputs["metrics"]["within_ceiling"] else 0.0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["anthropic", "openrouter", "none"], default="anthropic")
    ap.add_argument("--cases", default="cases", help="'cases' (hand-built) or 'cases_synth' (synthetic)")
    ap.add_argument("--dataset", default=None)
    ap.add_argument("--prefix", default="pr-review")
    a = ap.parse_args()
    from pr_reviewer.cli import load_dotenv

    load_dotenv(str(ROOT / ".env"))
    global CASES
    CASES = ROOT / "eval" / a.cases
    a.dataset = a.dataset or f"pr-review-{a.cases.replace('_', '-')}"
    if not os.getenv("LANGSMITH_API_KEY"):
        sys.exit("LANGSMITH_API_KEY not set")
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")
    if not os.getenv("LANGSMITH_AGENT_ID"):  # agent address and project are mutually exclusive
        os.environ.setdefault("LANGSMITH_PROJECT", "pr-review-agent")
    s = Settings.from_env()
    backend = (AnthropicBackend(s.model) if a.backend == "anthropic"
               else OpenRouterBackend(s.openrouter_model) if a.backend == "openrouter" else NullBackend())
    client = Client()
    ensure_dataset(client, a.dataset)
    res = client.evaluate(make_target(backend, s), data=a.dataset,
                          evaluators=[detection, false_finding, unexpected_findings, citation_accuracy, within_ceiling],
                          experiment_prefix=f"{a.prefix}-{a.backend}", max_concurrency=2,
                          metadata={"model": s.model, "max_cost_usd": s.max_cost_usd})
    print(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
