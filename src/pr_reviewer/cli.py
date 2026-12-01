"""CLI: review | eval | check-backend | collect-feedback | feedback-report | permissions"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from pr_reviewer import feedback, tracing
from pr_reviewer.backend import AnthropicBackend, Backend, NullBackend, OpenRouterBackend
from pr_reviewer.config import BACKENDS, Settings
from pr_reviewer.github_client import GitHubClient


def _backend(name: str | None, settings: Settings, require_llm: bool = False) -> Backend:
    """name None = REVIEW_BACKEND (default auto). auto = Anthropic if its key is set, else OpenRouter if its key is set,
    else no model. Keys are only checked for presence here and are never printed."""
    name = name or settings.backend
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
        if "/" in settings.model:
            sys.exit(f"REVIEW_MODEL is {settings.model!r}, an OpenRouter-style id. --backend anthropic needs an Anthropic model id "
                     "such as claude-sonnet-5-5: set REVIEW_MODEL, or use --backend openrouter.")
        return AnthropicBackend(settings.model)
    if not os.getenv("OPENROUTER_API_KEY"):
        sys.exit("OPENROUTER_API_KEY is not set (checked the environment and .env). Add it, or use --backend anthropic / none.")
    if "/" not in settings.openrouter_model:
        sys.exit(f"REVIEW_OPENROUTER_MODEL is {settings.openrouter_model!r} but OpenRouter ids look like provider/model "
                 "(for example anthropic/claude-sonnet-5.5). Run `uv run pr-review check-backend` to see valid ids.")
    return OpenRouterBackend(settings.openrouter_model, settings.openrouter_base_url, settings.openrouter_fallback_models)


def cmd_review(a) -> int:
    from pr_reviewer.graph import run_review
    from pr_reviewer.publisher import GitHubPublisher, StdoutPublisher
    from pr_reviewer.sources import GitHubPRSource, LocalPRSource

    s = Settings.from_env()
    # --dry-run and --local use StdoutPublisher: it prints the full review and never contacts GitHub. Do NOT also set
    # s.dry_run - that would make the graph skip the publisher, and nothing would be printed.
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

    s = Settings.from_env()
    if (a.backend or s.backend) == "none":  # offline baseline: nothing worth tracing; avoids ~5s/case of upload overhead
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
    tracing.init()
    rep = run_eval(Path(a.cases), Path(a.base), _backend(a.backend, s), s, a.only, a.split, a.limit)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"report-{Path(a.cases).name}-{rep['backend'].split(':')[0]}-{rep['split']}"
    (out / f"{stem}.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    md = render_markdown(rep)
    (out / f"{stem}.md").write_text(md, encoding="utf-8")
    print(md)
    return 0 if rep["aggregate"]["permission_boundary"]["all_passed"] else 1


def cmd_check_backend(a, client=None) -> int:
    """Verify the OpenRouter setup without running a model: key present and valid, model ids exist, prices, capabilities."""
    from pr_reviewer import openrouter as orr

    s = Settings.from_env()
    fails = 0

    def say(tag: str, msg: str) -> None:
        nonlocal fails
        fails += tag == "FAIL"
        print(f"[{tag}] {msg}")

    key = os.environ.get("OPENROUTER_API_KEY")
    info: dict = {}
    if not key:
        say("FAIL", "OPENROUTER_API_KEY is not set (checked the environment and .env). Create a key at https://openrouter.ai/settings/keys")
    else:
        try:
            code, info = orr.key_info(s.openrouter_base_url, key, client)
        except Exception as e:
            code, info = 0, {}
            say("WARN", f"could not reach {s.openrouter_base_url}: {type(e).__name__}")
        if code == 200:
            say("OK", f"API key is valid (credit usage so far: {info.get('usage')}, free tier: {info.get('is_free_tier')})")
        elif code == 401:
            say("FAIL", "OpenRouter rejected the API key (HTTP 401). Check OPENROUTER_API_KEY in .env")
        elif code:
            say("WARN", f"key check returned HTTP {code}")
    try:
        models = orr.list_models(s.openrouter_base_url, client)
    except Exception as e:
        say("FAIL", f"could not load the OpenRouter model list: {type(e).__name__}")
        return 1
    free_tier = bool(key) and bool(info.get("is_free_tier"))
    for i, mid in enumerate([s.openrouter_model, *s.openrouter_fallback_models]):
        label = "model" if i == 0 else f"fallback model {i}"
        m = orr.find_model(models, mid)
        if not m:
            near = ", ".join(orr.suggest(models, mid)) or "none found"
            say("FAIL", f"{label} {mid!r} is not offered by OpenRouter. Closest ids: {near}")
            continue
        p_in, p_out = orr.price_per_mtok(m)
        cap = orr.capabilities(m)
        mode = "native structured output" if cap["structured"] else "no native structured output; the agent will use its JSON-prompt mode"
        say("OK", f"{label} {mid!r}: ${p_in:.2f} in / ${p_out:.2f} out per million tokens, context {cap['context']}, {mode}")
        if i == 0 and (abs(p_in - s.price_in_per_mtok) > 1e-9 or abs(p_out - s.price_out_per_mtok) > 1e-9):
            say("WARN", f"REVIEW_PRICE_IN_PER_MTOK / REVIEW_PRICE_OUT_PER_MTOK are {s.price_in_per_mtok} / {s.price_out_per_mtok} "
                        f"but this model costs {p_in:.2f} / {p_out:.2f}; the cost ceiling uses the configured values")
        if free_tier and (p_in > 0 or p_out > 0):
            say("WARN", f"{mid!r} is a paid model and this account is on the free tier: calls will fail with HTTP 402 until "
                        "credits are added at https://openrouter.ai/settings/credits")
    print("\n" + ("Backend configuration looks usable." if not fails else f"{fails} problem(s) found."))
    return 1 if fails else 0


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
    backend_help = "model backend; default is REVIEW_BACKEND or auto (Anthropic key, else OpenRouter key, else none)"
    r = sub.add_parser("review", help="review one PR")
    r.add_argument("--repo")
    r.add_argument("--pr", type=int)
    r.add_argument("--local", help="review a local eval case dir instead of GitHub")
    r.add_argument("--base", default="eval/repo_base")
    r.add_argument("--backend", choices=BACKENDS, default=None, help=backend_help)
    r.add_argument("--require-llm", action="store_true", help="fail (exit 2) if no model key or if model calls fail")
    r.add_argument("--dry-run", action="store_true", help="print the full review; never post to GitHub")
    r.set_defaults(fn=cmd_review)
    e = sub.add_parser("eval", help="run the seeded-defect evaluation")
    e.add_argument("--cases", default="eval/cases")
    e.add_argument("--base", default="eval/repo_base")
    e.add_argument("--backend", choices=BACKENDS, default=None, help=backend_help)
    e.add_argument("--out", default="eval/results")
    e.add_argument("--only", nargs="*")
    e.add_argument("--split", choices=["dev", "holdout"], help="synthetic sets: tune on dev, report holdout")
    e.add_argument("--limit", type=int, help="max cases (cheap smoke run with a real model)")
    e.set_defaults(fn=cmd_eval)
    sub.add_parser("check-backend", help="verify the OpenRouter key, model ids and prices without running a model").set_defaults(fn=cmd_check_backend)
    c = sub.add_parser("collect-feedback", help="record which findings humans accepted")
    c.add_argument("--repo")
    c.add_argument("--pr", type=int, required=True)
    c.set_defaults(fn=cmd_collect)
    sub.add_parser("feedback-report").set_defaults(fn=cmd_report)
    sub.add_parser("permissions", help="offline permission-boundary tests").set_defaults(fn=cmd_permissions)
    a = p.parse_args(argv)
    return a.fn(a)
