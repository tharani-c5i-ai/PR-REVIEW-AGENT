"""Unified-diff parsing with exact new-file line numbers (needed for citations)."""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from typing import Optional

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


@dataclass
class DiffLine:
    kind: str  # ' ', '+', '-'
    old_no: Optional[int]
    new_no: Optional[int]
    text: str


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    header: str
    lines: list[DiffLine] = field(default_factory=list)


@dataclass
class FileDiff:
    path: str
    old_path: str = ""
    status: str = "modified"  # added | modified | deleted | renamed
    binary: bool = False
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def added_lines(self) -> dict[int, str]:
        return {l.new_no: l.text for h in self.hunks for l in h.lines if l.kind == "+" and l.new_no}

    def render_hunk(self, h: Hunk) -> str:
        out = [f"@@ -{h.old_start},{h.old_len} +{h.new_start},{h.new_len} @@{h.header}"]
        for l in h.lines:
            if l.kind == "+":
                out.append(f"{l.new_no:>5} + {l.text}")
            elif l.kind == "-":
                out.append(f"{'':>5} - {l.text}")
            else:
                out.append(f"{l.new_no:>5}   {l.text}")
        return "\n".join(out)

    def render(self) -> str:
        return "\n".join(self.render_hunk(h) for h in self.hunks)

    def changed_ranges(self) -> list[tuple[int, int]]:
        return [(h.new_start, h.new_start + max(h.new_len, 1) - 1) for h in self.hunks]


def parse_diff(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: Optional[FileDiff] = None
    hunk: Optional[Hunk] = None
    old_left = new_left = old_no = new_no = 0
    for raw in text.splitlines():
        if hunk is not None and (old_left > 0 or new_left > 0):
            if raw.startswith("\\"):
                continue
            if raw.startswith("+"):
                hunk.lines.append(DiffLine("+", None, new_no, raw[1:]))
                new_no += 1
                new_left -= 1
            elif raw.startswith("-"):
                hunk.lines.append(DiffLine("-", old_no, None, raw[1:]))
                old_no += 1
                old_left -= 1
            else:  # context (a blank context line may arrive with its leading space stripped)
                hunk.lines.append(DiffLine(" ", old_no, new_no, raw[1:] if raw.startswith(" ") else raw))
                old_no += 1
                new_no += 1
                old_left -= 1
                new_left -= 1
            continue
        hunk = None
        if raw.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*) b/(.*)$", raw)
            cur = FileDiff(path=m.group(2) if m else raw.split(" b/")[-1], old_path=m.group(1) if m else "")
            files.append(cur)
            continue
        if cur is None:
            continue
        m = HUNK_RE.match(raw)
        if m:
            os_, ol, ns, nl, hdr = m.groups()
            hunk = Hunk(int(os_), int(ol or 1), int(ns), int(nl or 1), hdr)
            cur.hunks.append(hunk)
            old_no, new_no = hunk.old_start, hunk.new_start
            old_left, new_left = hunk.old_len, hunk.new_len
        elif raw.startswith("new file mode"):
            cur.status = "added"
        elif raw.startswith("deleted file mode"):
            cur.status = "deleted"
        elif raw.startswith("rename to "):
            cur.status = "renamed"
            cur.path = raw[len("rename to "):]
        elif raw.startswith("+++ "):
            p = raw[4:].strip()
            if p == "/dev/null":
                cur.status = "deleted"
            elif p.startswith("b/"):
                cur.path = p[2:]
        elif raw.startswith("Binary files") or raw.startswith("GIT binary patch"):
            cur.binary = True
    return files


def matches_any(path: str, globs) -> bool:
    base = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(base, g) for g in globs)
