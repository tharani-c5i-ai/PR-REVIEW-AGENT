"""Where the PR comes from: GitHub API (CI) or a local fixture directory (evaluation / offline)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Protocol

from pr_reviewer.github_client import GitHubClient
from pr_reviewer.models import PRMeta


class PRSource(Protocol):
    def meta(self) -> PRMeta: ...
    def diff(self) -> str: ...
    def read(self, path: str, ref: str = "head") -> Optional[str]: ...  # ref: 'head' | 'base'
    def list_files(self, ref: str = "head") -> list[str]: ...


MAX_FILE_BYTES = 400_000


class LocalPRSource:
    """case_dir: pr.json, pr.diff, overlay/ (head versions of changed files). base_dir: the repo before the PR."""

    def __init__(self, case_dir: Path, base_dir: Path):
        self.case_dir, self.base_dir = Path(case_dir), Path(base_dir)

    def meta(self) -> PRMeta:
        return PRMeta(**json.loads((self.case_dir / "pr.json").read_text(encoding="utf-8")))

    def diff(self) -> str:
        return (self.case_dir / "pr.diff").read_text(encoding="utf-8")

    def read(self, path: str, ref: str = "head") -> Optional[str]:
        roots = [self.case_dir / "overlay", self.base_dir] if ref == "head" else [self.base_dir]
        for root in roots:
            p = root / path
            if p.is_file():
                return p.read_text(encoding="utf-8", errors="replace")[:MAX_FILE_BYTES]
        return None

    def list_files(self, ref: str = "head") -> list[str]:
        files = {p.relative_to(self.base_dir).as_posix() for p in self.base_dir.rglob("*") if p.is_file()}
        if ref == "head":
            ov = self.case_dir / "overlay"
            if ov.exists():
                files |= {p.relative_to(ov).as_posix() for p in ov.rglob("*") if p.is_file()}
        return sorted(files)


class GitHubPRSource:
    def __init__(self, client: GitHubClient, repo: str, number: int):
        self.c, self.repo, self.number = client, repo, number
        self._meta: Optional[PRMeta] = None
        self._tree: dict[str, list[str]] = {}

    def meta(self) -> PRMeta:
        if self._meta is None:
            d = self.c.get_json(f"/repos/{self.repo}/pulls/{self.number}")
            self._meta = PRMeta(
                repo=self.repo, number=self.number, title=d.get("title") or "", body=d.get("body") or "",
                author=(d.get("user") or {}).get("login", ""), head_sha=d["head"]["sha"],
                base_sha=d["base"]["sha"], base_ref=d["base"]["ref"],
            )
        return self._meta

    def diff(self) -> str:
        return self.c.get_text(f"/repos/{self.repo}/pulls/{self.number}", "application/vnd.github.v3.diff") or ""

    def _sha(self, ref: str) -> str:
        m = self.meta()
        return m.head_sha if ref == "head" else m.base_sha

    def read(self, path: str, ref: str = "head") -> Optional[str]:
        try:
            txt = self.c.get_text(f"/repos/{self.repo}/contents/{path}", "application/vnd.github.raw+json",
                                  {"ref": self._sha(ref)})
        except Exception:
            return None
        return txt[:MAX_FILE_BYTES] if txt else txt

    def list_files(self, ref: str = "head") -> list[str]:
        if ref not in self._tree:
            try:
                d = self.c.get_json(f"/repos/{self.repo}/git/trees/{self._sha(ref)}", {"recursive": "1"})
                self._tree[ref] = [t["path"] for t in d.get("tree", []) if t.get("type") == "blob"]
            except Exception:
                self._tree[ref] = []
        return self._tree[ref]
