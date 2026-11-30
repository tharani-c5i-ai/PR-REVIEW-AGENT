"""LangSmith observability.

Tracing is switched on purely by environment (LANGSMITH_TRACING=true, LANGSMITH_API_KEY, LANGSMITH_PROJECT).
Every graph node, LLM call, token count and latency is captured automatically by LangGraph/LangChain; this module
adds a named root run with PR metadata and records cost/time/acceptance as LangSmith feedback on that run.
Set LANGSMITH_HIDE_INPUTS=true / LANGSMITH_HIDE_OUTPUTS=true when reviewing private code.
"""
from __future__ import annotations

import os
import uuid
from typing import Any, Optional

from pr_reviewer.models import PRMeta


def tracing_enabled() -> bool:
    on = os.getenv("LANGSMITH_TRACING", os.getenv("LANGCHAIN_TRACING_V2", "")).lower() == "true"
    return on and bool(os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY"))


def init() -> None:
    """Defaults only; real env wins. A run is addressed by an agent (LANGSMITH_AGENT_ID + _ENVIRONMENT) OR a project,
    never both - the SDK leaves calls untraced if both are set - so the project fallback applies only without an agent id."""
    if not tracing_enabled():
        return
    os.environ.setdefault("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")
    if os.getenv("LANGSMITH_AGENT_ID"):
        if os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT"):
            import sys

            print("warning: LANGSMITH_AGENT_ID and LANGSMITH_PROJECT are both set; LangSmith will not trace "
                  "unaddressed calls. Unset LANGSMITH_PROJECT.", file=sys.stderr)
    else:
        os.environ.setdefault("LANGSMITH_PROJECT", "pr-review-agent")


def run_config(meta: PRMeta, run_id: uuid.UUID, backend_name: str, extra_tags: Optional[list[str]] = None) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "run_name": f"pr-review {meta.repo}#{meta.number}",
        "tags": ["pr-review", f"backend:{backend_name}", *(extra_tags or [])],
        "metadata": {
            "repo": meta.repo, "pr_number": meta.number, "head_sha": meta.head_sha, "base_sha": meta.base_sha,
            "author": meta.author, "backend": backend_name,
            "agent_id": os.getenv("LANGSMITH_AGENT_ID"), "agent_environment": os.getenv("LANGSMITH_AGENT_ENVIRONMENT"),
        },
    }


def _client():
    from langsmith import Client

    return Client()


def flush() -> None:
    if not tracing_enabled():
        return
    try:
        from langchain_core.tracers.langchain import wait_for_all_tracers

        wait_for_all_tracers()
    except Exception:
        pass


def log_feedback(run_id: str, key: str, score: Optional[float] = None, value: Any = None, comment: Optional[str] = None) -> bool:
    """Attach feedback to a root run. Returns False (never raises) if tracing is off or the call fails."""
    if not tracing_enabled():
        return False
    try:
        _client().create_feedback(run_id=run_id, key=key, score=score, value=value, comment=comment)
        return True
    except Exception:
        return False


def log_run_metrics(run_id: str, metrics: dict[str, Any], n_findings: int) -> None:
    log_feedback(run_id, "cost_usd", score=float(metrics.get("cost_usd", 0)))
    log_feedback(run_id, "review_seconds", score=float(metrics.get("seconds", 0)))
    log_feedback(run_id, "within_ceiling", score=1.0 if metrics.get("within_ceiling") else 0.0,
                 comment=f"stopped_by={metrics.get('stopped_by')}")
    log_feedback(run_id, "findings_posted", score=float(n_findings))
