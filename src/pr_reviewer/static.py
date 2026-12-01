"""Deterministic checks: rule patterns, secret scan, tests-required. Cheap, precise, zero LLM cost."""
from __future__ import annotations

import re
from typing import Callable, Optional

from pr_reviewer.diff import FileDiff, matches_any
from pr_reviewer.models import Category, Finding, Severity
from pr_reviewer.rules import Rule, RuleSet

SECRET_PATTERNS = [
    ("AWS access key id", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("API secret key", re.compile(r"\b(sk|rk)_(live|test)_[A-Za-z0-9]{16,}\b")),
    ("OpenRouter/Anthropic API key", re.compile(r"\bsk-(?:or|ant)-[A-Za-z0-9_-]{8,}")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("LangSmith API key", re.compile(r"\blsv2_(?:pt|sk)_[A-Za-z0-9_]{10,}")),
    ("credential assignment",
     re.compile(r"""(?i)\b\w*(api[_-]?key|secret|token|passwd|password)\w*\s*[:=]\s*["'][^"'\s]{8,}["']""")),
]
_SAFE = re.compile(r"(?i)os\.environ|getenv|secrets\.|<[^>]+>|changeme|your[_-]|xxxx|placeholder|\$\{")
_NEW_ARROW = re.compile(r"^\s*export\s+(?:default\s+)?const\s+([A-Za-z]\w*)\s*(?::[^=]+)?=\s*(?:async\s*)?\(")
_NEW_DEF = re.compile(r"^\s*(?:async\s+def|def|function|func|export\s+(?:async\s+)?function)\s+([A-Za-z]\w*)")


def _mask(m: "re.Match") -> str:
    s = m.group(0)
    for q in ('"', "'"):  # NAME = "value": keep the name and quotes, hide only the value
        i = s.find(q)
        if i != -1 and s.endswith(q) and i < len(s) - 1:
            return s[: i + 1] + "***REDACTED***" + q
    return s[:4] + "***REDACTED***"  # bare token: keep a 4-character hint


def redact_secrets(text: str) -> str:
    for _, rx in SECRET_PATTERNS:
        text = rx.sub(_mask, text)
    return text


def _mk(rule: Rule, f: FileDiff, line: int, text: str, title: str, expl: str, conf: float = 1.0) -> Finding:
    return Finding(
        path=f.path, line=line, severity=rule.severity, category=rule.category, rule_id=rule.id, title=title,
        explanation=expl, evidence=redact_secrets(text.strip())[:200], confidence=conf, source="static",
    )


def run_static(files: list[FileDiff], ruleset: RuleSet, read_base: Optional[Callable[[str], Optional[str]]] = None) -> list[Finding]:
    """read_base(path) -> file text at the PR's base, used to tell genuinely new functions from re-aligned diff lines."""
    out: list[Finding] = []
    for r in ruleset.rules:
        if r.kind == "pattern" and r.pattern:
            rx = re.compile(r.pattern)
            for f in files:
                if not r.applies_to(f.path):
                    continue
                for n, t in sorted(f.added_lines.items()):
                    if rx.search(t):
                        out.append(_mk(r, f, n, t, r.title, r.description or f"Violates {r.id}."))
        elif r.kind == "secrets":
            for f in files:
                if not r.applies_to(f.path):
                    continue
                for n, t in sorted(f.added_lines.items()):
                    if _SAFE.search(t):
                        continue
                    for name, rx in SECRET_PATTERNS:
                        if rx.search(t):
                            out.append(_mk(r, f, n, t, f"Possible hard-coded secret ({name})",
                                           "Secrets in source are exposed to everyone with repo access and persist in "
                                           "git history. Load from an environment variable or secret manager and "
                                           "rotate this credential."))
                            break
        elif r.kind == "requires_test":
            tests = [f.path for f in files if matches_any(f.path, r.test_paths)]
            for f in files:
                if not r.applies_to(f.path) or matches_any(f.path, r.test_paths):
                    continue
                stem = f.path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lstrip("_")
                covered = bool(tests) if r.test_match == "any" else any(stem in t.rsplit("/", 1)[-1] for t in tests)
                if covered:
                    continue
                for n, t in sorted(f.added_lines.items()):
                    m = _NEW_DEF.match(t) or _NEW_ARROW.match(t)
                    if m and not m.group(1).startswith("_"):
                        base = (read_base(f.old_path or f.path) if read_base and f.status != "added" else None) or ""
                        if re.search(r"\b" + re.escape(m.group(1)) + r"\b\s*\(", base):
                            continue  # name already existed before this PR
                        out.append(_mk(r, f, n, t, f"New function `{m.group(1)}` has no accompanying test change",
                                       r.description or "New behaviour must ship with tests.", conf=0.9))
                        break  # one finding per file
    return out
