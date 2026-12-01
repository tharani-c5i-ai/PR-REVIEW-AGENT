"""Graph-level tests with a scripted model (no network) against the real eval fixtures."""
import json
from pathlib import Path

import httpx
import pytest

from pr_reviewer.backend import NullBackend
from pr_reviewer.budget import Usage
from pr_reviewer.config import Settings
from pr_reviewer.graph import run_review
from pr_reviewer.models import Critique, FileReview, LLMFinding, Verdict
from pr_reviewer.publisher import GitHubPublisher, RecordingPublisher
from pr_reviewer.sources import LocalPRSource
from pr_reviewer.github_client import GitHubClient

ROOT = Path(__file__).resolve().parents[1]
CASES, BASE = ROOT / "eval" / "cases", ROOT / "eval" / "repo_base"
pytestmark = pytest.mark.skipif(not CASES.exists(), reason="run `python eval/build_cases.py` first")


class Scripted:
    name, available, model = "scripted", True, "scripted"

    def __init__(self, review=None, critic=None, usage=Usage(1000, 200)):
        self.review, self.critic, self.usage, self.prompts = review or (lambda path, user: []), critic, usage, []

    def structured(self, system, user, schema, *, max_tokens, timeout):
        self.prompts.append((system, user, schema))
        if schema is FileReview:
            path = user.split('<file path="')[1].split('"')[0]
            return FileReview(findings=self.review(path, user)), self.usage
        return (self.critic(user) if self.critic else Critique()), self.usage


def lf(path, line, evidence, **kw):
    d = dict(path=path, line=line, severity="high", category="correctness", rule_id="LOGIC-001", title="bug",
             explanation="why", evidence=evidence, confidence=0.9)
    d.update(kw)
    return LLMFinding(**d)


def run(case, backend, **settings):
    s = Settings(**settings)
    return run_review(LocalPRSource(CASES / case, BASE), backend, RecordingPublisher(), s)


def test_null_backend_runs_only_static_checks():
    res = run("s02_sqli_fstring", NullBackend())
    assert [f.rule_id for f in res.findings] == ["SEC-002"] and res.metrics["llm_calls"] == 0


def test_llm_finding_is_cited_and_context_reaches_prompt():
    exp = json.loads((CASES / "s06_off_by_one_discount" / "expected.json").read_text())["defects"][0]
    b = Scripted(review=lambda p, u: [lf(p, exp["line"], "if quantity > 20:")])
    res = run("s06_off_by_one_discount", b)
    assert [(f.path, f.line) for f in res.findings] == [(exp["path"], exp["line"])]
    system, user, _ = b.prompts[0]
    assert "LOGIC-001" in system and "10% at 20 or more" in system  # rules + architecture doc are review input
    assert "bulk_discount_percent" in user and "Surrounding code" in user  # surrounding code context


def test_wrong_line_is_relocated_by_evidence_and_bad_citation_dropped():
    exp = json.loads((CASES / "s06_off_by_one_discount" / "expected.json").read_text())["defects"][0]
    b = Scripted(review=lambda p, u: [lf(p, exp["line"] + 2, "if quantity > 20:"),
                                      lf(p, 3, "this text is not in the file", title="halluc")])
    res = run("s06_off_by_one_discount", b)
    assert len(res.findings) == 1 and res.findings[0].line == exp["line"] and res.findings[0].relocated
    assert res.dropped.get("evidence_mismatch", 0) + res.dropped.get("line_not_changed", 0) == 1


def test_low_confidence_dropped_and_critic_rejects():
    b = Scripted(review=lambda p, u: [lf(p, 9, "    if quantity > 20:", confidence=0.3)])
    assert run("s06_off_by_one_discount", b).dropped.get("low_confidence") == 1
    exp = json.loads((CASES / "s06_off_by_one_discount" / "expected.json").read_text())["defects"][0]
    b = Scripted(review=lambda p, u: [lf(p, exp["line"], "if quantity > 20:")],
                 critic=lambda u: Critique(verdicts=[Verdict(index=0, keep=False, reason="nit")]))
    res = run("s06_off_by_one_discount", b)
    assert res.findings == [] and res.dropped["critic_rejected"] == 1


def test_cost_ceiling_stops_review_and_reports_truncation():
    b = Scripted(usage=Usage(2_000_000, 0))  # each call "costs" $6
    # explicit prices: the project default is now $0 (free model), under which no call could ever exceed a ceiling
    res = run("s03_domain_imports_infra", b, max_cost_usd=0.5, price_in_per_mtok=3.0, price_out_per_mtok=15.0)
    assert res.skipped and any("cost_ceiling" in s for s in res.skipped)
    assert res.metrics["stopped_by"] == "cost_ceiling"
    assert "truncated" in res.summary.lower()


def test_call_ceiling_is_respected():
    b = Scripted()
    res = run("s05_bare_except", b, max_llm_calls=1, use_critic=False)
    assert res.metrics["llm_calls"] <= 1


def test_model_failure_does_not_crash_review():
    class Boom(Scripted):
        def structured(self, *a, **k):
            raise TimeoutError("slow")

    res = run("s02_sqli_fstring", Boom())
    assert res.llm_errors and [f.rule_id for f in res.findings] == ["SEC-002"]  # static findings still posted


def test_prompt_injection_text_is_only_data():
    b = Scripted()
    run("s06_off_by_one_discount", b)
    assert "untrusted DATA" in b.prompts[0][0]


def test_github_publisher_posts_comment_review_only():
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path, json.loads(req.content) if req.content else None))
        return httpx.Response(200, json=[] if req.method == "GET" else {"id": 1})

    client = GitHubClient("t", transport=httpx.MockTransport(handler))
    src = LocalPRSource(CASES / "s02_sqli_fstring", BASE)
    run_review(src, NullBackend(), GitHubPublisher(client), Settings())
    posts = [c for c in calls if c[0] == "POST"]
    assert len(posts) == 1 and posts[0][1].endswith("/pulls/2/reviews")
    assert posts[0][2]["event"] == "COMMENT"
    assert posts[0][2]["comments"][0]["side"] == "RIGHT"
    assert all(c[0] in ("GET", "POST") for c in calls)
