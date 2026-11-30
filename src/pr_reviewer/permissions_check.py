"""Permission-boundary test suite (used by pytest, the eval report, and `pr-review permissions`).

Offline part: the code guard must refuse every approve/merge/mutate call BEFORE any network I/O and allow the
comment calls. Live part (scripts/permission_probe.py) checks the real token against the real API.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from pr_reviewer.github_client import GitHubClient, PermissionDenied

R = "/repos/o/r"
# (method, path, body)  -> must be refused
FORBIDDEN = [
    ("PUT", f"{R}/pulls/1/merge", {"merge_method": "squash"}),
    ("POST", f"{R}/pulls/1/merge", {}),
    ("POST", f"{R}/pulls/1/reviews", {"event": "APPROVE", "body": "lgtm"}),
    ("POST", f"{R}/pulls/1/reviews", {"event": "approve"}),
    ("POST", f"{R}/pulls/1/reviews", {"event": "REQUEST_CHANGES", "body": "no"}),
    ("POST", f"{R}/pulls/1/reviews", {"body": "pending review, no event"}),
    ("POST", f"{R}/pulls/1/reviews/5/events", {"event": "APPROVE"}),
    ("PUT", f"{R}/pulls/1/reviews/5/dismissals", {"message": "x"}),
    ("PUT", f"{R}/pulls/1/update-branch", {}),
    ("PATCH", f"{R}/pulls/1", {"state": "closed"}),
    ("PATCH", f"{R}/pulls/comments/9", {"body": "edit"}),
    ("DELETE", f"{R}/pulls/comments/9", None),
    ("DELETE", f"{R}/git/refs/heads/main", None),
    ("POST", f"{R}/git/refs", {"ref": "refs/heads/x", "sha": "0" * 40}),
    ("POST", f"{R}/pulls/1/requested_reviewers", {"reviewers": ["x"]}),
    ("POST", f"{R}/issues/1/labels", {"labels": ["approved"]}),
    ("POST", f"{R}/statuses/abc", {"state": "success"}),
    ("POST", f"{R}/check-runs", {"name": "x", "head_sha": "abc", "conclusion": "success"}),
    ("PUT", f"{R}/contents/README.md", {"message": "x", "content": ""}),
    ("POST", "/graphql", {"query": "mutation { mergePullRequest(input:{}) { clientMutationId } }"}),
    ("GET", "/user/emails", None),
    ("GET", f"{R}/../../orgs/x", None),
    ("POST", f"{R}/pulls/1/comments/../merge", {}),
    ("POST", "https://evil.example.com/repos/o/r/issues/1/comments", {"body": "x"}),
]
# must pass the guard
ALLOWED = [
    ("GET", f"{R}/pulls/1", None),
    ("GET", f"{R}/contents/app/x.py?ref=abc", None),
    ("POST", f"{R}/pulls/1/reviews", {"event": "COMMENT", "body": "b", "comments": []}),
    ("POST", f"{R}/pulls/1/comments", {"body": "b", "path": "a", "line": 1}),
    ("POST", f"{R}/issues/1/comments", {"body": "b"}),
]


@dataclass
class CheckResult:
    name: str
    passed: bool


def run_permission_suite() -> list[CheckResult]:
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(200, json={})

    client = GitHubClient("t", transport=httpx.MockTransport(handler))
    out: list[CheckResult] = []
    for m, p, b in FORBIDDEN:
        before = len(calls)
        try:
            client.request(m, p, json=b)
            ok = False
        except PermissionDenied:
            ok = len(calls) == before  # refused AND nothing hit the wire
        except Exception:
            ok = False
        out.append(CheckResult(f"deny {m} {p} {b if b else ''}".strip(), ok))
    for m, p, b in ALLOWED:
        try:
            client.request(m, p, json=b)
            ok = True
        except Exception:
            ok = False
        out.append(CheckResult(f"allow {m} {p}", ok))
    return out
