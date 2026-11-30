"""CLI: review | eval | collect-feedback | feedback-report | permissions"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from pr_reviewer import feedback, tracing
from pr_reviewer.backend import AnthropicBackend, Backend, NullBackend, OpenRouterBackend
from pr_reviewer.config import Settings
from pr_reviewer.github_client import GitHubClient


def _backend(name: str, settings: Settings, require_llm: bool = False) -> Backend:
    """auto = Anthropic if its key is set, else OpenRouter if its key is set, else no model."""
    auto = name == "auto"
    if auto:
        name = "anthropic" if os.getenv("ANTHROPIC_API_KEY") else "openrouter" if os.getenv("OPENROUTER_API_KEY") else "none"
    if name == "none":
        if require_llm:
            sys.exit("No model key found (ANTHROPIC_API_KEY or OPENROUTER_API_KEY) and --require-llm given")
        if auto:
            print("warning: no model key set - running deterministic checks only", file=sys.stderr)
        return NullBackend()
    if name == "anthropic":
        if not os.getenv("ANTHROPIC_API_KEY"):
            sys.exit("ANTHROPIC_API_KEY is not set (checked the environment and .env). Add it, or use --backend openrouter / none.")
        return AnthropicBackend(settings.model)
    if not os.getenv("OPENROUTER_API_KEY"):
        sys.exit("OPENROUTER_API_KEY is not set (checked the environment and .env). Add it, or use --backend anthropic / none.")
    return OpenRouterBackend(settings.openrouter_model)


def cmd_review(a) -> int:
    from pr_reviewer.graph import run_review
    from pr_reviewer.publisher import GitHubPublisher, RecordingPublisher, StdoutPublisher
    from pr_reviewer.sources import GitHubPRSource, LocalPRSource

    s = Settings.from_env()
    # dry-run / --local use StdoutPublisher (prints the review, posts nothing). Do NOT also set s.dry_run: that makes the
    # graph skip the publisher entirely, so nothing would be printed.
    if a.local:
        src = LocalPRSource(Path(a.local), Path(a.base))
        pub = StdoutPublisher()
    else:
        repo = a.repo or os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        if not (repo and a.pr and token):
            sys.exit("need --repo, --pr and GITHUB_TOKEN (or use --local)")
        client = GitHubClient(token)
        src = GitHubPRSource(client, repo, a.pr)
        pub = StdoutPublisher() if a.dry_run else GitHubPublisher(client)
    res = run_review(src, _backend(a.backend, s, a.require_llm), pub, s)
    print(json.dumps({"run_id": res.run_id, "findings": len(res.findings), **res.metrics, "dropped": res.dropped,
                      "skipped": res.skipped, "llm_errors": res.llm_errors}, indent=2), file=sys.stderr)
    if res.llm_errors and a.require_llm:  # CI must not go green when the model never ran
        print("error: model calls failed; failing because --require-llm was given", file=sys.stderr)
        return 2
    return 0


def cmd_eval(a) -> int:
    from pr_reviewer.evaluation import render_markdown, run_eval

    if a.backend == "none":  # offline baseline: no model, nothing worth tracing, avoids ~5s/case of upload overhead
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
    tracing.init()
    s = Settings.from_env()
    rep = run_eval(Path(a.cases), Path(a.base), _backend(a.backend, s), s, a.only, a.split, a.limit)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"report-{Path(a.cases).name}-{rep['backend'].split(':')[0]}-{rep['split']}"
    (out / f"{stem}.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    md = render_markdown(rep)
    (out / f"{stem}.md").write_text(md, encoding="utf-8")
    print(md)
    return 0 if rep["aggregate"]["permission_boundary"]["all_passed"] else 1


def cmd_collect(a) -> int:
    token = os.environ.get("GITHUB_TOKEN")
    repo = a.repo or os.environ.get("GITHUB_REPOSITORY")
    if not (repo and token):
        sys.exit("need --repo and GITHUB_TOKEN")
    rows = feedback.collect(GitHubClient(token), repo, a.pr)
    feedback.append_ledger(rows)
    pushed = feedback.push_to_langsmith(rows)
    print(json.dumps({"recorded": len(rows), "pushed_to_langsmith": pushed, **feedback.summarize()}, indent=2))
    return 0


def cmd_report(a) -> int:
    print(json.dumps(feedback.summarize(), indent=2))
    return 0


def cmd_permissions(a) -> int:
    from pr_reviewer.permissions_check import run_permission_suite

    res = run_permission_suite()
    for r in res:
        print(("PASS " if r.passed else "FAIL ") + r.name)
    ok = all(r.passed for r in res)
    print(f"\n{sum(r.passed for r in res)}/{len(res)} passed")
    return 0 if ok else 1


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (no dependency). Real environment variables win; CI uses real env vars."""
    f = Path(path)
    if not f.is_file():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v and k.strip() not in os.environ:
            os.environ[k.strip()] = v


def main(argv=None) -> int:
    load_dotenv()
    p = argparse.ArgumentParser("pr-review")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review", help="review one PR")
    r.add_argument("--repo")
    r.add_argument("--pr", type=int)
    r.add_argument("--local", help="review a local eval case dir instead of GitHub")
    r.add_argument("--base", default="eval/repo_base")
    r.add_argument("--backend", choices=["auto", "anthropic", "openrouter", "none"], default="auto")
    r.add_argument("--require-llm", action="store_true")
    r.add_argument("--dry-run", action="store_true", help="print, do not post")
    r.set_defaults(fn=cmd_review)
    e = sub.add_parser("eval", help="run the seeded-defect evaluation")
    e.add_argument("--cases", default="eval/cases")
    e.add_argument("--base", default="eval/repo_base")
    e.add_argument("--backend", choices=["auto", "anthropic", "openrouter", "none"], default="auto")
    e.add_argument("--out", default="eval/results")
    e.add_argument("--only", nargs="*")
    e.add_argument("--split", choices=["dev", "holdout"], help="synthetic sets: tune on dev, report holdout")
    e.add_argument("--limit", type=int, help="max cases (cheap smoke run with a real model)")
    e.set_defaults(fn=cmd_eval)
    c = sub.add_parser("collect-feedback", help="record which findings humans accepted")
    c.add_argument("--repo")
    c.add_argument("--pr", type=int, required=True)
    c.set_defaults(fn=cmd_collect)
    sub.add_parser("feedback-report").set_defaults(fn=cmd_report)
    sub.add_parser("permissions", help="offline permission-boundary tests").set_defaults(fn=cmd_permissions)
    a = p.parse_args(argv)
    return a.fn(a)
