"""Where findings go: stdout (dry run), memory (eval), or GitHub as a COMMENT-only review."""
from __future__ import annotations

import re
import sys
from typing import Optional, Protocol

from pr_reviewer.github_client import GitHubClient
from pr_reviewer.models import SEVERITY_RANK, Finding, PRMeta, Severity
from pr_reviewer.static import redact_secrets

MARKER = "<!-- pr-review-agent run={run} finding={fid} sev={sev} -->"
MARKER_RE = re.compile(r"<!-- pr-review-agent run=(\S+) finding=(\S+) sev=(\S+) -->")


def render_comment(f: Finding, run_id: str) -> str:
    rule = f" · {f.rule_id}" if f.rule_id else ""
    body = [f"**{f.severity.value.upper()}** · {f.category.value}{rule} — {f.title}", "", f.explanation.strip()]
    if f.evidence:
        body += ["", f"`{f.evidence.strip()[:160]}`"]
    if f.suggestion:
        body += ["", f"**Suggested fix:** {f.suggestion.strip()}"]
    body += ["", f"<sub>Automated review · confidence {f.confidence:.2f} · 👍 if useful, 👎 if not. "
                 "Advisory only — this bot cannot approve or merge.</sub>",
             MARKER.format(run=run_id, fid=f.id, sev=f.severity.value)]
    return redact_secrets("\n".join(body))


def render_summary(meta: PRMeta, findings: list[Finding], metrics: dict, skipped: list[str], dropped: dict) -> str:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.severity.value] = counts.get(f.severity.value, 0) + 1
    head = "No issues found." if not findings else "Findings: " + ", ".join(
        f"{n} {s}" for s, n in sorted(counts.items(), key=lambda kv: SEVERITY_RANK[Severity(kv[0])]))
    lines = [f"### Automated PR review — {head}", ""]
    for f in findings:
        lines.append(f"- **{f.severity.value}** `{f.path}:{f.line}` {f.title}")
    if skipped:
        lines += ["", f"_Review truncated by ceiling — not reviewed: {len(skipped)} unit(s) ({'; '.join(skipped[:3])})._"]
    lines += ["", f"<sub>cost ${metrics.get('cost_usd', 0):.4f} / ${metrics.get('max_cost_usd', 0):.2f} · "
                  f"{metrics.get('seconds', 0):.1f}s / {metrics.get('max_seconds', 0):.0f}s · "
                  f"{metrics.get('llm_calls', 0)} LLM calls · dropped for bad citation/low confidence: "
                  f"{sum(dropped.values())}. Read + comment only; a human decides.</sub>"]
    return redact_secrets("\n".join(lines))


def render_terminal(meta: PRMeta, findings: list[Finding], extras: Optional[dict] = None) -> str:
    """Plain-text, ASCII-only review for the terminal: severity, file:line, why, code, fix, failures and metrics."""
    x = extras or {}
    m, errors, dropped = x.get("metrics", {}), x.get("llm_errors", []), x.get("dropped", {})
    skipped = [s for s in x.get("skipped", []) if not s.endswith("llm_error")]
    backend = x.get("backend", "none")
    out = [f"PR review: {meta.repo}#{meta.number} - {meta.title}",
           "Mode: " + ("deterministic checks only (no model)" if backend == "none" else f"model {backend}"),
           "Nothing was posted to GitHub.", ""]
    if findings:
        counts: dict[str, int] = {}
        for f in findings:
            counts[f.severity.value] = counts.get(f.severity.value, 0) + 1
        by_sev = ", ".join(f"{n} {s}" for s, n in sorted(counts.items(), key=lambda kv: SEVERITY_RANK[Severity(kv[0])]))
        out.append(f"Result: {len(findings)} finding(s): {by_sev}")
    else:
        out.append("Result: NO FINDINGS - nothing to report."
                   + (" (Only the deterministic checks ran; no model was used.)" if backend == "none" else ""))
    for f in findings:
        rule = f" | {f.rule_id}" if f.rule_id else ""
        out += ["", f"[{f.severity.value.upper()}] {f.path}:{f.line}   {f.category.value}{rule}", f"  {f.title}"]
        if f.explanation.strip():
            out.append(f"  Why:  {f.explanation.strip()}")
        if f.evidence.strip():
            out.append(f"  Code: {f.evidence.strip()[:160]}")
        if f.suggestion:
            out.append(f"  Fix:  {f.suggestion.strip()}")
    if errors:
        out += ["", f"WARNING: {len(errors)} model call(s) failed, so this review is incomplete:"] + [f"  - {e}" for e in errors]
    if skipped:
        out += ["", "Not reviewed (limits reached): " + "; ".join(skipped[:5])]
    out += ["", f"Metrics: cost ${m.get('cost_usd', 0):.4f} of ${m.get('max_cost_usd', 0):.2f} | "
                f"time {m.get('seconds', 0):.1f}s of {m.get('max_seconds', 0):.0f}s | model calls {m.get('llm_calls', 0)} | "
                f"tokens {m.get('input_tokens', 0)} in / {m.get('output_tokens', 0)} out | dropped {sum(dropped.values())}"]
    return redact_secrets("\n".join(out))


def _safe_print(text: str) -> None:
    """print() that cannot crash on a console encoding (e.g. cp1252) that lacks a character from the model."""
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(text.encode(enc, "replace").decode(enc))


class Publisher(Protocol):
    def publish(self, meta: PRMeta, findings: list[Finding], summary: str, run_id: str, extras: Optional[dict] = None) -> dict: ...


class RecordingPublisher:
    def __init__(self):
        self.calls: list[dict] = []

    def publish(self, meta, findings, summary, run_id, extras=None):
        rec = {"posted": len(findings), "summary": summary, "comments": [render_comment(f, run_id) for f in findings]}
        self.calls.append(rec)
        return {"posted": len(findings)}


class StdoutPublisher:
    """Prints the review; never talks to GitHub. Used for --dry-run and --local, so skipping publication never means
    skipping the output."""

    def publish(self, meta, findings, summary, run_id, extras=None):
        _safe_print(render_terminal(meta, findings, extras))
        return {"posted": 0, "dry_run": True}


class GitHubPublisher:
    """One COMMENT review with inline comments. Idempotent across pushes: findings already posted are skipped."""

    def __init__(self, client: GitHubClient):
        self.c = client

    def publish(self, meta, findings, summary, run_id, extras=None):
        repo, n = meta.repo, meta.number
        seen: set[str] = set()
        try:
            for c in self.c.paginate(f"/repos/{repo}/pulls/{n}/comments"):
                m = MARKER_RE.search(c.get("body") or "")
                if m:
                    seen.add(m.group(2))
        except Exception:
            pass
        new = [f for f in findings if f.id not in seen]
        payload = {
            "commit_id": meta.head_sha, "event": "COMMENT", "body": summary,
            "comments": [{"path": f.path, "line": f.line, "side": "RIGHT", "body": render_comment(f, run_id)} for f in new],
        }
        r = self.c.post(f"/repos/{repo}/pulls/{n}/reviews", payload)
        if r.status_code == 422 and new:  # a line GitHub can't anchor: fall back to listing in the body
            payload["comments"] = []
            payload["body"] = summary + "\n\n" + "\n\n".join(f"`{f.path}:{f.line}`\n" + render_comment(f, run_id) for f in new)
            r = self.c.post(f"/repos/{repo}/pulls/{n}/reviews", payload)
        r.raise_for_status()
        return {"posted": len(new), "skipped_duplicates": len(findings) - len(new), "status": r.status_code}
