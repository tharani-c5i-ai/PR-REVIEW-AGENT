"""Read the change in the context of the code it touches: surrounding lines, imported modules' signatures,
call sites of changed functions, and the matching tests."""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Optional

from pr_reviewer.config import Settings
from pr_reviewer.diff import FileDiff, matches_any
from pr_reviewer.sources import PRSource

CODE_EXT = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".rb", ".rs", ".c", ".cc", ".cpp", ".h")
_SIG = re.compile(r"^\s*(?:async\s+def|def|class|function|interface|enum|export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|interface|type|enum)|func|type)\s+\w+")
_DEF_NAME = re.compile(r"^\s*(?:async\s+def|def|class|function|func)\s+([A-Za-z_]\w*)")
_JS_IMPORT = re.compile(r"""from\s+['"]((?:\.{1,2}/|@/)[^'"]+)['"]|require\(\s*['"]((?:\.{1,2}/|@/)[^'"]+)['"]\s*\)""")


@dataclass
class FileContext:
    path: str
    surrounding: str = ""
    related: list[tuple[str, str]] = field(default_factory=list)
    usages: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)

    def render(self, max_chars: int) -> str:
        parts = []
        if self.surrounding:
            parts.append(f"### Surrounding code in {self.path} (head version)\n{self.surrounding}")
        for p, sig in self.related:
            parts.append(f"### Imported module {p} (signatures)\n{sig}")
        if self.usages:
            parts.append("### Call sites of changed functions elsewhere in the repo\n" + "\n".join(self.usages))
        if self.test_files:
            parts.append("### Existing related test files\n" + "\n".join(self.test_files))
        txt = "\n\n".join(parts)
        return txt if len(txt) <= max_chars else txt[:max_chars] + "\n[context truncated]"


def _windows(fd: FileDiff, n_lines: int, total: int) -> list[tuple[int, int]]:
    rs = sorted((max(1, a - n_lines), min(total, b + n_lines)) for a, b in fd.changed_ranges())
    merged: list[list[int]] = []
    for a, b in rs:
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _py_imports(src: str) -> list[str]:
    mods: list[str] = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.append(node.module)
            mods += [f"{node.module}.{a.name}" for a in node.names]
    return mods


def _resolve_imports(path: str, text: str, files: set[str]) -> list[str]:
    found: list[str] = []
    if path.endswith(".py"):
        for m in _py_imports(text):
            base = m.replace(".", "/")
            for cand in (f"{base}.py", f"{base}/__init__.py"):
                if cand in files and cand != path and cand not in found:
                    found.append(cand)
    else:
        d = path.rsplit("/", 1)[0] if "/" in path else ""
        for m in _JS_IMPORT.finditer(text):
            rel = m.group(1) or m.group(2)
            # "@/x" is the TS path alias for the repo root (tsconfig "paths": {"@/*": ["./*"]}); others are relative
            parts = [p for p in (("" if rel.startswith("@/") else d) + "/" + (rel[2:] if rel.startswith("@/") else rel)).split("/") if p]
            stack: list[str] = []
            for p in parts:
                if p == "..":
                    if stack:
                        stack.pop()
                elif p != ".":
                    stack.append(p)
            base = "/".join(stack)
            for ext in ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js"):
                if base + ext in files and base + ext != path:
                    found.append(base + ext)
                    break
    return found[:4]


def _signatures(text: str, limit: int = 40) -> str:
    out = [f"{i}: {l.rstrip()}" for i, l in enumerate(text.splitlines(), 1) if _SIG.match(l)]
    return "\n".join(out[:limit])


def build_contexts(source: PRSource, files: list[FileDiff], s: Settings, max_scan_files: int = 80) -> dict[str, FileContext]:
    all_files = set(source.list_files("head"))
    code_files = [p for p in sorted(all_files) if p.endswith(CODE_EXT)]
    contexts: dict[str, FileContext] = {}
    for fd in files:
        ctx = FileContext(path=fd.path)
        head = source.read(fd.path, "head") or ""
        lines = head.splitlines()
        if head and fd.status != "added":
            blocks = [
                "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(a, b + 1))
                for a, b in _windows(fd, s.context_lines, len(lines))
            ]
            ctx.surrounding = "\n   ...\n".join(blocks)
        for rel in _resolve_imports(fd.path, head, all_files):
            body = source.read(rel, "head")
            if body:
                sig = _signatures(body)
                if sig:
                    ctx.related.append((rel, sig))
        names = {m.group(1) for t in fd.added_lines.values() if (m := _DEF_NAME.match(t))}
        names = {n for n in names if not n.startswith("__")}
        if names:
            rx = re.compile(r"\b(" + "|".join(map(re.escape, sorted(names))) + r")\s*\(")
            for other in code_files[:max_scan_files]:
                if other == fd.path or len(ctx.usages) >= 6:
                    continue
                body = source.read(other, "head") or ""
                for i, l in enumerate(body.splitlines(), 1):
                    if rx.search(l) and not _DEF_NAME.match(l):
                        ctx.usages.append(f"{other}:{i}: {l.strip()}")
                        if len(ctx.usages) >= 6:
                            break
        stem = fd.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        ctx.test_files = [p for p in sorted(all_files)
                          if stem and stem in p.rsplit("/", 1)[-1] and matches_any(p, ["tests/*", "test_*", "*_test.*", "*.test.*", "*.spec.*"])
                          and p != fd.path][:3]
        contexts[fd.path] = ctx
    return contexts
