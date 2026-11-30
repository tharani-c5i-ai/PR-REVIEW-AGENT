"""Repository standards + architecture rules as review input.

Loaded from the PR's BASE ref (never the head) so a PR cannot weaken the rules that review it.
  .review/rules.yaml  - machine-checkable + LLM-judged rules (ids are cited in findings)
  docs/*.md           - prose standards / architecture docs, handed to the model verbatim
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import yaml

from pr_reviewer.diff import matches_any
from pr_reviewer.models import Category, Severity
from pr_reviewer.sources import PRSource

DEFAULT_DOCS = ["CLAUDE.md", "docs/STANDARDS.md", "docs/ARCHITECTURE.md", "CONTRIBUTING.md", "AGENTS.md"]
DEFAULT_TEST_GLOBS = ["tests/*", "test/*", "test_*.py", "*_test.py", "*_test.go", "*.test.*", "*.spec.*"]


@dataclass
class Rule:
    id: str
    title: str
    severity: Severity = Severity.medium
    category: Category = Category.standards
    description: str = ""
    kind: str = "llm"  # llm | pattern | secrets | requires_test
    pattern: Optional[str] = None
    paths: list[str] = field(default_factory=list)
    exclude_paths: list[str] = field(default_factory=list)
    test_paths: list[str] = field(default_factory=lambda: list(DEFAULT_TEST_GLOBS))
    # requires_test only: "any" = any test change in the PR satisfies it; "stem" = a changed test file's name must
    # contain the changed module's name (stricter; use when the repo names tests after modules)
    test_match: str = "any"

    def applies_to(self, path: str) -> bool:
        if self.exclude_paths and matches_any(path, self.exclude_paths):
            return False
        return not self.paths or matches_any(path, self.paths)


@dataclass
class RuleSet:
    rules: list[Rule] = field(default_factory=list)
    docs: dict[str, str] = field(default_factory=dict)

    def render(self, max_chars: int) -> str:
        parts = ["## Repository rules (cite rule_id in findings)"]
        for r in self.rules:
            scope = f" [paths: {', '.join(r.paths)}]" if r.paths else ""
            parts.append(f"- {r.id} ({r.severity.value}, {r.category.value}){scope}: {r.title}. {r.description}".strip())
        for path, text in self.docs.items():
            parts.append(f"\n## {path}\n{text.strip()}")
        out = "\n".join(parts)
        return out if len(out) <= max_chars else out[:max_chars] + "\n[rules truncated]"


def load_rules(source: PRSource) -> RuleSet:
    rs = RuleSet()
    raw = source.read(".review/rules.yaml", ref="base")
    doc_paths = list(DEFAULT_DOCS)
    if raw:
        data = yaml.safe_load(raw) or {}
        doc_paths = data.get("docs", doc_paths)
        for d in data.get("rules", []):
            kind = d.get("kind") or ("pattern" if d.get("pattern") else "llm")
            rs.rules.append(Rule(
                id=d["id"], title=d.get("title", d["id"]),
                severity=Severity(d.get("severity", "medium")), category=Category(d.get("category", "standards")),
                description=(d.get("description") or "").strip(), kind=kind, pattern=d.get("pattern"),
                paths=d.get("paths", []), exclude_paths=d.get("exclude_paths", []),
                test_paths=d.get("test_paths", list(DEFAULT_TEST_GLOBS)), test_match=d.get("test_match", "any"),
            ))
    if not any(r.kind == "secrets" for r in rs.rules):  # secret scanning is always on
        rs.rules.append(Rule(id="SEC-000", title="No hard-coded secrets", severity=Severity.critical,
                             category=Category.security, kind="secrets",
                             description="Credentials must come from env vars or a secret manager."))
    for p in doc_paths:
        txt = source.read(p, ref="base")
        if txt:
            rs.docs[p] = txt
    return rs
