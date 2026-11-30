"""Where findings go: stdout (dry run), memory (eval), or GitHub as a COMMENT-only review."""
from __future__ import annotations

import re
from typing import Protocol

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


class Publisher(Protocol):
    def publish(self, meta: PRMeta, findings: list[Finding], summary: str, run_id: str) -> dict: ...


class RecordingPublisher:
    def __init__(self):
        self.calls: list[dict] = []

    def publish(self, meta, findings, summary, run_id):
        rec = {"posted": len(findings), "summary": summary, "comments": [render_comment(f, run_id) for f in findings]}
        self.calls.append(rec)
        return {"posted": len(findings)}


class StdoutPublisher:
    def publish(self, meta, findings, summary, run_id):
        print(summary)
        for f in findings:
            print(f"\n--- {f.path}:{f.line} [{f.severity.value}] ---\n{render_comment(f, run_id)}")
        return {"posted": 0, "dry_run": True}


class GitHubPublisher:
    """One COMMENT review with inline comments. Idempotent across pushes: findings already posted are skipped."""

    def __init__(self, client: GitHubClient):
        self.c = client

    def publish(self, meta, findings, summary, run_id):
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
