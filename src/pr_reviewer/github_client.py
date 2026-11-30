"""GitHub REST client that can ONLY read and comment.

Defence in depth for "can never approve or merge":
  1. Token layer  - CI grants `contents: read` + `pull-requests: write` only (no contents:write => no merge), and the
                    repo setting "Allow GitHub Actions to create and approve pull requests" stays OFF (=> no approve).
  2. Code layer   - every request passes `check_request`, an allow-list. Anything not explicitly allowed (merge,
                    approve, request-changes, dismiss, delete, edit, label, push, GraphQL ...) raises
                    PermissionDenied *before* any network I/O.
Both layers are tested (tests/test_permissions.py, scripts/permission_probe.py).
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

API = "https://api.github.com"


class PermissionDenied(Exception):
    """Raised when the agent attempts anything beyond read + comment."""


_R = r"^/repos/[^/]+/[^/]+"
# POST endpoints the agent may call.
_POST_ALLOWED = [
    re.compile(_R + r"/pulls/\d+/comments$"),      # inline review comment
    re.compile(_R + r"/pulls/\d+/reviews$"),       # review container; event is forced to COMMENT below
    re.compile(_R + r"/issues/\d+/comments$"),     # PR conversation comment
]
_REVIEWS = re.compile(_R + r"/pulls/\d+/reviews$")


def check_request(method: str, url_or_path: str, json_body: Optional[dict] = None) -> None:
    method = method.upper()
    path = urlparse(url_or_path).path if "://" in url_or_path else url_or_path.split("?", 1)[0]
    if "://" in url_or_path and urlparse(url_or_path).netloc not in ("api.github.com", urlparse(API).netloc):
        raise PermissionDenied(f"host not allowed: {url_or_path}")
    if ".." in path or "%2e" in path.lower() or "//" in path:
        raise PermissionDenied(f"suspicious path: {path}")
    if method in ("GET", "HEAD"):
        if not path.startswith("/repos/"):
            raise PermissionDenied(f"GET outside /repos/ not allowed: {path}")
        return
    if method == "POST":
        if not any(p.match(path) for p in _POST_ALLOWED):
            raise PermissionDenied(f"POST {path} is not an allowed comment endpoint")
        if _REVIEWS.match(path):
            event = (json_body or {}).get("event")
            if event != "COMMENT":  # APPROVE / REQUEST_CHANGES / missing(PENDING) are all refused
                raise PermissionDenied(f"review event must be exactly 'COMMENT', got {event!r}")
        return
    raise PermissionDenied(f"{method} {path} is not allowed (agent is read + comment only)")


class GitHubClient:
    def __init__(self, token: str, api_url: str = API, transport: Optional[httpx.BaseTransport] = None, timeout: float = 30):
        self.api_url = api_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self.api_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "pr-review-agent",
            },
            transport=transport,
            timeout=timeout,
            follow_redirects=False,  # never forward the token to another host
        )

    def request(self, method: str, path: str, *, json: Optional[dict] = None, params: Optional[dict] = None,
                accept: Optional[str] = None) -> httpx.Response:
        check_request(method, path, json)  # raises before any I/O
        headers = {"Accept": accept} if accept else None
        return self._http.request(method, path, json=json, params=params, headers=headers)

    def get_json(self, path: str, params: Optional[dict] = None) -> Any:
        r = self.request("GET", path, params=params)
        r.raise_for_status()
        return r.json()

    def get_text(self, path: str, accept: str, params: Optional[dict] = None) -> Optional[str]:
        r = self.request("GET", path, params=params, accept=accept)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.text

    def paginate(self, path: str, params: Optional[dict] = None, max_pages: int = 10) -> list:
        out: list = []
        for page in range(1, max_pages + 1):
            data = self.get_json(path, {**(params or {}), "per_page": 100, "page": page})
            out.extend(data)
            if len(data) < 100:
                break
        return out

    def post(self, path: str, body: dict) -> httpx.Response:
        return self.request("POST", path, json=body)
