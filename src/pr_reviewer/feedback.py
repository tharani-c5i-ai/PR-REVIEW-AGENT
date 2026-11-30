"""Record which findings the human reviewer accepted.

Signals (all read-only API calls):
  accepted  - 👍/❤️/🎉/🚀 reaction on the bot's inline comment
  rejected  - 👎/😕 reaction
  addressed - the comment became outdated (the cited line changed in a later commit) -> heuristic "fixed"
  pending   - no signal yet
Rows go to a JSONL ledger (artifact in CI) and, when tracing is on, to LangSmith as `human_accepted` feedback on the
review's root run so acceptance can be sliced by prompt/model version.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Optional

from pr_reviewer import tracing
from pr_reviewer.github_client import GitHubClient
from pr_reviewer.publisher import MARKER_RE

POSITIVE = {"+1", "heart", "hooray", "rocket"}
NEGATIVE = {"-1", "confused"}
LEDGER = Path(".review-data/feedback.jsonl")


def classify(comment: dict, reactions: list[dict]) -> str:
    pos = sum(1 for r in reactions if r.get("content") in POSITIVE)
    neg = sum(1 for r in reactions if r.get("content") in NEGATIVE)
    if neg > pos:
        return "rejected"
    if pos > 0:
        return "accepted"
    if comment.get("position") is None and comment.get("original_position") is not None:
        return "addressed"
    return "pending"


def collect(client: GitHubClient, repo: str, pr: int) -> list[dict]:
    rows = []
    for c in client.paginate(f"/repos/{repo}/pulls/{pr}/comments"):
        m = MARKER_RE.search(c.get("body") or "")
        if not m:
            continue
        run_id, fid, sev = m.groups()
        reactions = client.get_json(f"/repos/{repo}/pulls/comments/{c['id']}/reactions")
        rows.append({"repo": repo, "pr": pr, "comment_id": c["id"], "run_id": run_id, "finding_id": fid,
                     "severity": sev, "path": c.get("path"), "status": classify(c, reactions)})
    return rows


def append_ledger(rows: list[dict], path: Path = LEDGER) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    latest = {(r["repo"], r["comment_id"]): r for r in load_ledger(path)}
    for r in rows:
        latest[(r["repo"], r["comment_id"])] = r  # a later status supersedes an earlier one
    path.write_text("\n".join(json.dumps(r) for r in latest.values()) + "\n", encoding="utf-8")
    return len(rows)


def load_ledger(path: Path = LEDGER) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def push_to_langsmith(rows: list[dict]) -> int:
    n = 0
    for r in rows:
        if r["status"] == "pending":
            continue
        ok = tracing.log_feedback(r["run_id"], "human_accepted", score=0.0 if r["status"] == "rejected" else 1.0,
                                  comment=f"{r['status']} · finding {r['finding_id']} · {r['severity']}")
        n += int(ok)
    return n


def summarize(rows: Optional[list[dict]] = None) -> dict:
    rows = load_ledger() if rows is None else rows
    c = Counter(r["status"] for r in rows)
    decided = c["accepted"] + c["addressed"] + c["rejected"]
    by_sev: dict[str, dict] = {}
    for r in rows:
        d = by_sev.setdefault(r["severity"], Counter())
        d[r["status"]] += 1
    return {
        "total": len(rows), **{k: c[k] for k in ("accepted", "addressed", "rejected", "pending")},
        "acceptance_rate": round((c["accepted"] + c["addressed"]) / decided, 3) if decided else None,
        "by_severity": {k: dict(v) for k, v in by_sev.items()},
    }
