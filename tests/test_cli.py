"""The review command as a user sees it: --dry-run output for a defective PR, a clean PR, model findings, model failures,
key hygiene, and proof that dry-run never posts to GitHub. No network (see conftest.py)."""
import json
from pathlib import Path

import httpx
import pytest

from pr_reviewer import cli
from pr_reviewer.backend import BackendError
from pr_reviewer.budget import Usage
from pr_reviewer.cli import main
from pr_reviewer.github_client import GitHubClient
from pr_reviewer.models import Critique, FileReview, LLMFinding

ROOT = Path(__file__).resolve().parents[1]
CASES, BASE = ROOT / "eval" / "cases_ts", ROOT / "eval" / "ts_base"
DEFECT, CLEAN = CASES / "ts_s05_hardcoded_token", CASES / "ts_c02_adds_vitest_with_callout"
pytestmark = pytest.mark.skipif(not CASES.exists(), reason="run `python eval/ts_cases.py` first")
KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"


def review(case, *flags):
    return main(["review", "--local", str(case), "--base", str(BASE), *flags])


class Scripted:
    """A model backend that never touches the network."""

    name, available = "scripted:test", True

    def __init__(self, finding=None, error=None):
        self.finding, self.error = finding, error

    def structured(self, system, user, schema, *, max_tokens, timeout):
        if self.error:
            raise self.error
        if schema is FileReview:
            path = user.split('<file path="')[1].split('"')[0]
            return FileReview(findings=[self.finding(path)] if self.finding else []), Usage(1000, 200)
        return Critique(), Usage(100, 10)


# ------------------------------------------------------------------ dry-run shows the review
def test_dry_run_prints_findings_for_a_defective_pr(capsys):
    rc = review(DEFECT, "--dry-run", "--backend", "none")
    out, err = capsys.readouterr()
    assert rc == 0
    assert "[CRITICAL] lib/config.ts:2" in out                       # severity, file, line
    assert "security | SEC-001" in out and "Possible hard-coded secret" in out
    assert "Why:" in out and "Code:" in out                          # explanation and the offending line
    assert "Result: 1 finding(s): 1 critical" in out
    assert "Nothing was posted to GitHub" in out
    assert "Metrics: cost $0.0000 of $0.50" in out and "model calls 0" in out   # metrics stay visible
    assert "cb_8f3a9c1d2e7b4a6f9d0c1e5b" not in out                  # the secret itself is masked
    assert json.loads(err)["findings"] == 1                          # machine-readable metrics on stderr


def test_dry_run_says_clearly_when_there_are_no_findings(capsys):
    rc = review(CLEAN, "--dry-run", "--backend", "none")
    out, _ = capsys.readouterr()
    assert rc == 0
    assert "Result: NO FINDINGS - nothing to report." in out
    assert "no model was used" in out                                # honest about what ran
    assert "Metrics:" in out and "[CRITICAL]" not in out


def test_local_without_dry_run_also_prints(capsys):
    review(DEFECT, "--backend", "none")
    assert "SEC-001" in capsys.readouterr().out


def test_model_findings_show_severity_location_and_explanation(capsys, monkeypatch):
    case = CASES / "ts_s01_bulk_create_unvalidated_status"
    line = json.loads((case / "expected.json").read_text())["defects"][0]["line"]
    f = lambda path: LLMFinding(path=path, line=line, severity="high", category="correctness", rule_id="STATUS-001",
                                title="Status is not validated", explanation="Unvalidated status can corrupt the pipeline.",
                                evidence="status: i.status as Status", suggestion="Validate against STATUSES.", confidence=0.9)
    monkeypatch.setattr(cli, "_backend", lambda *a, **k: Scripted(finding=f))
    rc = review(case, "--dry-run")
    out, _ = capsys.readouterr()
    assert rc == 0
    assert f"[HIGH] app/api/issues/bulk/route.ts:{line}" in out and "STATUS-001" in out
    assert "Why:  Unvalidated status can corrupt the pipeline." in out and "Fix:  Validate against STATUSES." in out
    assert "Mode: model scripted:test" in out and "model calls 2" in out   # review call + critic call


# ------------------------------------------------------------------ failures are visible, not silent
def test_failed_model_calls_are_reported_and_fail_ci_only_with_require_llm(capsys, monkeypatch):
    err = BackendError("Insufficient OpenRouter credits for 'x/y' (HTTP 402). Add credits at https://openrouter.ai/settings/credits", "credits")
    monkeypatch.setattr(cli, "_backend", lambda *a, **k: Scripted(error=err))
    case = CASES / "ts_s01_bulk_create_unvalidated_status"
    assert review(case, "--dry-run") == 0
    out, _ = capsys.readouterr()
    assert "WARNING: 1 model call(s) failed" in out and "Insufficient OpenRouter credits" in out and "Result: NO FINDINGS" in out
    assert review(case, "--dry-run", "--require-llm") == 2
    assert "failing because --require-llm" in capsys.readouterr().err


def test_api_keys_never_appear_in_terminal_output(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setattr(cli, "_backend", lambda *a, **k: Scripted(error=RuntimeError(f"Incorrect API key provided: {KEY}")))
    review(CASES / "ts_s01_bulk_create_unvalidated_status", "--dry-run")
    out, err = capsys.readouterr()
    assert KEY not in out + err and "0123456789abcdef0123" not in out + err


def test_model_backend_without_key_exits_with_instructions():
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY"):
        review(DEFECT, "--dry-run", "--backend", "openrouter")


# ------------------------------------------------------------------ dry-run against a (mocked) GitHub PR
def github_client_factory(calls):
    real = GitHubClient
    diff = (DEFECT / "pr.diff").read_text(encoding="utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        path = req.url.path
        if req.method == "POST":
            return httpx.Response(200, json={"id": 1})
        if path.endswith("/pulls/7"):
            if "diff" in req.headers.get("accept", ""):
                return httpx.Response(200, text=diff)
            return httpx.Response(200, json={"title": "Add config", "body": "", "user": {"login": "u"}, "head": {"sha": "h"},
                                             "base": {"sha": "b", "ref": "master"}})
        if path.endswith("/pulls/7/comments"):
            return httpx.Response(200, json=[])
        if "/contents/" in path:
            rel = path.split("/contents/", 1)[1]
            for root in (DEFECT / "overlay", BASE):
                if (root / rel).is_file():
                    return httpx.Response(200, text=(root / rel).read_text(encoding="utf-8"))
            return httpx.Response(404, json={})
        if "/git/trees/" in path:
            return httpx.Response(200, json={"tree": []})
        return httpx.Response(404, json={})

    return lambda token: real(token, transport=httpx.MockTransport(handler))


def test_dry_run_on_a_github_pr_displays_findings_and_never_posts(capsys, monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_not_a_real_token_for_tests")
    monkeypatch.setattr(cli, "GitHubClient", github_client_factory(calls))
    rc = main(["review", "--repo", "o/r", "--pr", "7", "--dry-run", "--backend", "none"])
    out, _ = capsys.readouterr()
    assert rc == 0 and "SEC-001" in out and "lib/config.ts:2" in out
    assert calls and all(method == "GET" for method, _ in calls), calls     # nothing but reads
    assert "ghp_not_a_real_token_for_tests" not in out


def test_without_dry_run_the_same_pr_posts_exactly_one_comment_review(capsys, monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_not_a_real_token_for_tests")
    monkeypatch.setattr(cli, "GitHubClient", github_client_factory(calls))
    assert main(["review", "--repo", "o/r", "--pr", "7", "--backend", "none"]) == 0
    posts = [c for c in calls if c[0] == "POST"]
    assert posts == [("POST", "/repos/o/r/pulls/7/reviews")]
