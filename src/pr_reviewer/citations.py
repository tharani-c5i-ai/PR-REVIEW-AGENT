"""Citation verification: every posted finding must point at a line this PR actually added, and (for LLM findings)
quote that line. Wrong line numbers are relocated by evidence when unambiguous, otherwise dropped."""
from __future__ import annotations

import re
from typing import Optional

from pr_reviewer.diff import FileDiff
from pr_reviewer.models import Finding


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _first_line(ev: str) -> str:
    return next((l for l in ev.splitlines() if l.strip()), "")


def normalize_path(p: str) -> str:
    p = p.strip().replace("\\", "/")
    for pre in ("a/", "b/", "./"):
        if p.startswith(pre):
            p = p[len(pre):]
    return p


def validate(f: Finding, files: dict[str, FileDiff]) -> Optional[str]:
    """None if the citation is sound, else the reason it is not."""
    fd = files.get(f.path)
    if fd is None:
        return "file_not_in_diff"
    added = fd.added_lines
    if f.line not in added:
        return "line_not_changed"
    if f.source == "llm":
        ev = _norm(_first_line(f.evidence))
        if not ev:
            return "no_evidence"
        if ev not in _norm(added[f.line]):
            return "evidence_mismatch"
    return None


def resolve(f: Finding, files: dict[str, FileDiff], window: int = 5) -> tuple[Optional[Finding], Optional[str]]:
    reason = validate(f, files)
    if reason is None:
        return f, None
    if f.source == "llm" and reason in ("line_not_changed", "evidence_mismatch") and f.path in files:
        ev = _norm(_first_line(f.evidence))
        if ev:
            cands = sorted((n for n, t in files[f.path].added_lines.items() if ev in _norm(t)),
                           key=lambda n: abs(n - f.line))
            if cands and (abs(cands[0] - f.line) <= window or len(cands) == 1):
                return f.model_copy(update={"line": cands[0], "relocated": True}), None
    return None, reason
