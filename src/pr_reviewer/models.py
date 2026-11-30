"""Typed data contracts shared across the graph."""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class Severity(str, Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    info = "info"


SEVERITY_RANK = {Severity.critical: 0, Severity.high: 1, Severity.medium: 2, Severity.low: 3, Severity.info: 4}


class Category(str, Enum):
    security = "security"
    correctness = "correctness"
    architecture = "architecture"
    standards = "standards"
    testing = "testing"
    privacy = "privacy"
    performance = "performance"
    maintainability = "maintainability"


class LLMFinding(BaseModel):
    """Schema the model must return for each issue."""

    path: str = Field(description="Repo-relative path of the file (exactly as given).")
    line: int = Field(description="NEW-file line number printed left of the '+' line the issue is on.")
    severity: Severity
    category: Category
    rule_id: Optional[str] = Field(default=None, description="ID of the violated repository rule, if any.")
    title: str = Field(description="One-line summary, <= 90 chars.")
    explanation: str = Field(description="Why this is a problem, grounded in the code shown. 1-4 sentences.")
    evidence: str = Field(description="Verbatim copy of the code on the cited line (no line number, no '+').")
    suggestion: Optional[str] = Field(default=None, description="Concrete fix, short.")
    confidence: float = Field(default=0.7, description="0..1 confidence the issue is real.")


class FileReview(BaseModel):
    findings: list[LLMFinding] = Field(default_factory=list)


class Verdict(BaseModel):
    index: int
    keep: bool
    reason: str = ""


class Critique(BaseModel):
    verdicts: list[Verdict] = Field(default_factory=list)


class Finding(LLMFinding):
    source: Literal["static", "llm"] = "llm"
    relocated: bool = False

    @property
    def id(self) -> str:
        key = f"{self.path}|{self.rule_id or self.category.value}|{(self.evidence or self.title).strip()}"
        return hashlib.sha1(key.encode()).hexdigest()[:10]


class PRMeta(BaseModel):
    repo: str = "local/repo"
    number: int = 0
    title: str = ""
    body: str = ""
    author: str = ""
    head_sha: str = ""
    base_sha: str = ""
    base_ref: str = "main"


class ReviewResult(BaseModel):
    run_id: str
    pr: PRMeta
    findings: list[Finding]
    candidates: list[Finding] = Field(default_factory=list, description="Findings before citation verification.")
    dropped: dict[str, int] = Field(default_factory=dict)
    skipped: list[str] = Field(default_factory=list)
    llm_errors: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    published: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
