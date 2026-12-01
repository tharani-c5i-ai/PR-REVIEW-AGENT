"""The LangGraph review pipeline.

  load_pr -> parse_diff -> gather_context -> load_rules -> static_checks -> plan
        plan --(Send per file, parallel)--> review_unit --> verify -> critic -> publish
        plan --(no model / nothing to review)-----------> verify

Each node is a traced span in LangSmith. Cost/time ceilings are enforced inside review_unit/critic via Budget.
"""
from __future__ import annotations

import operator
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from pr_reviewer import tracing
from pr_reviewer.backend import Backend, BackendError
from pr_reviewer.budget import Budget
from pr_reviewer.citations import normalize_path, resolve
from pr_reviewer.config import Settings
from pr_reviewer.context import FileContext, build_contexts
from pr_reviewer.diff import FileDiff, matches_any, parse_diff
from pr_reviewer.models import (SEVERITY_RANK, Critique, FileReview, Finding, PRMeta, ReviewResult, Severity)
from pr_reviewer.prompts import ReviewUnit, build_critic_prompt, build_review_prompt
from pr_reviewer.publisher import Publisher, render_summary
from pr_reviewer.rules import RuleSet, load_rules
from pr_reviewer.sources import PRSource
from pr_reviewer.static import redact_secrets, run_static


class ReviewState(TypedDict, total=False):
    run_id: str
    pr: PRMeta
    raw_diff: str
    files: list[FileDiff]
    ignored: list[str]
    contexts: dict[str, FileContext]
    ruleset: RuleSet
    rules_text: str
    static_findings: list[Finding]
    units: list[ReviewUnit]
    llm_findings: Annotated[list[Finding], operator.add]
    skipped: Annotated[list[str], operator.add]
    llm_errors: Annotated[list[str], operator.add]
    candidates: list[Finding]
    final_findings: list[Finding]
    dropped: dict[str, int]
    summary: str
    published: dict


@dataclass
class Ctx:
    source: PRSource
    backend: Backend
    publisher: Publisher
    settings: Settings
    budget: Budget


def _err_text(e: Exception) -> str:
    """One readable line for a failed model call. BackendError messages are already actionable; keys are scrubbed."""
    msg = str(e) if isinstance(e, BackendError) else f"{type(e).__name__}: {e}"
    return redact_secrets(msg)[:600]


def _split_hunks(fd: FileDiff, max_chars: int) -> list[str]:
    chunks, cur = [], ""
    for h in fd.hunks:
        r = fd.render_hunk(h)
        if cur and len(cur) + len(r) > max_chars:
            chunks.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + r
    if cur:
        chunks.append(cur)
    return chunks or [""]


def build_graph(c: Ctx):
    s = c.settings

    def load_pr(state: ReviewState):
        return {"pr": c.source.meta(), "raw_diff": c.source.diff()}

    def parse(state: ReviewState):
        files, ignored = [], []
        for f in parse_diff(state["raw_diff"]):
            if f.binary or f.status == "deleted" or not f.hunks or matches_any(f.path, s.ignore_globs):
                ignored.append(f.path)
            else:
                files.append(f)
        return {"files": files, "ignored": ignored}

    def gather_context(state: ReviewState):
        return {"contexts": build_contexts(c.source, state["files"], s)}

    def rules(state: ReviewState):
        rs = load_rules(c.source)
        return {"ruleset": rs, "rules_text": rs.render(s.max_rules_chars)}

    def static_checks(state: ReviewState):
        return {"static_findings": run_static(state["files"], state["ruleset"], lambda p: c.source.read(p, "base"))}

    def plan(state: ReviewState):
        static_paths = {f.path for f in state["static_findings"]}
        ranked = sorted(state["files"], key=lambda f: (f.path not in static_paths, -sum(len(l.text) for h in f.hunks for l in h.lines)))
        units: list[ReviewUnit] = []
        skipped: list[str] = []
        for i, fd in enumerate(ranked):
            if i >= s.max_files:
                skipped.append(f"{fd.path}: over_file_limit")
                continue
            ctx = state["contexts"][fd.path].render(s.max_context_chars)
            sf = [f for f in state["static_findings"] if f.path == fd.path]
            for chunk in _split_hunks(fd, s.max_unit_chars):
                units.append(ReviewUnit(path=fd.path, diff_text=chunk, context_text=ctx, static_found=sf))
        return {"units": units, "skipped": skipped}

    def fan_out(state: ReviewState):
        if not c.backend.available or not state.get("units"):
            return "verify"
        return [Send("review_unit", {"unit": u, "pr": state["pr"], "rules_text": state["rules_text"]}) for u in state["units"]]

    def review_unit(p: dict):
        unit: ReviewUnit = p["unit"]
        system, user = build_review_prompt(p["pr"], unit, p["rules_text"])
        reserved, reason = c.budget.reserve(len(system) + len(user), s.max_output_tokens)
        if reason:
            return {"skipped": [f"{unit.path}: {reason}"]}
        try:
            parsed, usage = c.backend.structured(system, user, FileReview, max_tokens=s.max_output_tokens,
                                                 timeout=c.budget.remaining_seconds())
        except Exception as e:  # fail closed on this unit, keep reviewing others
            c.budget.settle(reserved, None)
            return {"llm_errors": [f"{unit.path}: {_err_text(e)}"], "skipped": [f"{unit.path}: llm_error"]}
        c.budget.settle(reserved, usage)
        out = []
        for lf in (parsed.findings if parsed else []):
            d = lf.model_dump()
            d["path"] = unit.path
            d["confidence"] = min(1.0, max(0.0, d.get("confidence") or 0.0))
            out.append(Finding(**d, source="llm"))
        return {"llm_findings": out}

    def verify(state: ReviewState):
        files = {f.path: f for f in state["files"]}
        cands = list(state["static_findings"]) + [f.model_copy(update={"path": normalize_path(f.path)}) for f in state.get("llm_findings", [])]
        dropped: dict[str, int] = {}

        def drop(why: str):
            dropped[why] = dropped.get(why, 0) + 1

        ok: list[Finding] = []
        for f in cands:
            r, why = resolve(f, files)
            if r is None:
                drop(why or "bad_citation")
            elif r.source == "llm" and r.confidence < s.min_confidence:
                drop("low_confidence")
            else:
                ok.append(r)
        # de-duplicate: same file+line, or an LLM finding repeating a static finding for the same rule nearby
        ok.sort(key=lambda f: (f.source != "static", SEVERITY_RANK[f.severity], -f.confidence))
        kept: list[Finding] = []
        for f in ok:
            dup = any(k.path == f.path and (k.line == f.line or (k.rule_id and k.rule_id == f.rule_id and abs(k.line - f.line) <= 3)
                                            or k.id == f.id) for k in kept)
            if dup:
                drop("duplicate")
            else:
                kept.append(f)
        kept.sort(key=lambda f: (SEVERITY_RANK[f.severity], f.path, f.line))
        if len(kept) > s.max_findings:
            for _ in kept[s.max_findings:]:
                drop("over_cap")
            kept = kept[: s.max_findings]
        return {"candidates": cands, "final_findings": kept, "dropped": dropped}

    def critic(state: ReviewState):
        findings = state["final_findings"]
        idx = [i for i, f in enumerate(findings) if f.source == "llm"]
        if not (s.use_critic and c.backend.available and idx):
            return {}
        llm_f = [findings[i] for i in idx]
        files = {f.path: f for f in state["files"]}
        diffs = {f.path: files[f.path].render()[:6000] for f in llm_f if f.path in files}
        system, user = build_critic_prompt(llm_f, diffs)
        reserved, reason = c.budget.reserve(len(system) + len(user), 1500)
        if reason:
            return {"skipped": [f"critic: {reason}"]}  # fail open: keep findings, note it
        try:
            parsed, usage = c.backend.structured(system, user, Critique, max_tokens=1500, timeout=c.budget.remaining_seconds())
        except Exception as e:
            c.budget.settle(reserved, None)
            return {"llm_errors": [f"critic: {_err_text(e)}"]}
        c.budget.settle(reserved, usage)
        reject = {v.index for v in (parsed.verdicts if parsed else []) if not v.keep}
        drop_ids = {id(llm_f[i]) for i in reject if 0 <= i < len(llm_f)}
        dropped = dict(state.get("dropped", {}))
        if drop_ids:
            dropped["critic_rejected"] = len(drop_ids)
        return {"final_findings": [f for f in findings if id(f) not in drop_ids], "dropped": dropped}

    def publish(state: ReviewState):
        findings = state["final_findings"]
        summary = render_summary(state["pr"], findings, c.budget.snapshot(), state.get("skipped", []), state.get("dropped", {}))
        if s.dry_run:
            return {"summary": summary, "published": {"dry_run": True}}
        extras = {"metrics": c.budget.snapshot(), "skipped": state.get("skipped", []), "dropped": state.get("dropped", {}),
                  "llm_errors": state.get("llm_errors", []), "backend": c.backend.name}
        return {"summary": summary, "published": c.publisher.publish(state["pr"], findings, summary, state["run_id"], extras=extras)}

    g = StateGraph(ReviewState)
    for name, fn in [("load_pr", load_pr), ("parse_diff", parse), ("gather_context", gather_context),
                     ("load_rules", rules), ("static_checks", static_checks), ("plan", plan),
                     ("review_unit", review_unit), ("verify", verify), ("critic", critic), ("publish", publish)]:
        g.add_node(name, fn)
    g.add_edge(START, "load_pr")
    g.add_edge("load_pr", "parse_diff")
    g.add_edge("parse_diff", "gather_context")
    g.add_edge("gather_context", "load_rules")
    g.add_edge("load_rules", "static_checks")
    g.add_edge("static_checks", "plan")
    g.add_conditional_edges("plan", fan_out, ["review_unit", "verify"])
    g.add_edge("review_unit", "verify")
    g.add_edge("verify", "critic")
    g.add_edge("critic", "publish")
    g.add_edge("publish", END)
    return g.compile()


def run_review(source: PRSource, backend: Backend, publisher: Publisher, settings: Optional[Settings] = None,
               extra_tags: Optional[list[str]] = None) -> ReviewResult:
    settings = settings or Settings.from_env()
    tracing.init()
    run_id = uuid.uuid4()
    budget = Budget(settings.max_cost_usd, settings.max_seconds, settings.max_llm_calls,
                    settings.price_in_per_mtok, settings.price_out_per_mtok)
    graph = build_graph(Ctx(source, backend, publisher, settings, budget))
    meta = source.meta()
    state = graph.invoke({"run_id": str(run_id)}, config=tracing.run_config(meta, run_id, backend.name, extra_tags))
    metrics = budget.snapshot()
    result = ReviewResult(
        run_id=str(run_id), pr=state["pr"], findings=state["final_findings"], candidates=state.get("candidates", []),
        dropped=state.get("dropped", {}), skipped=state.get("skipped", []), llm_errors=state.get("llm_errors", []),
        metrics=metrics, published=state.get("published", {}), summary=state.get("summary", ""),
    )
    tracing.flush()
    tracing.log_run_metrics(result.run_id, metrics, len(result.findings))
    return result
