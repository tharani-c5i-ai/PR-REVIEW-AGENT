import httpx
import pytest

from pr_reviewer.github_client import GitHubClient, PermissionDenied, check_request
from pr_reviewer.permissions_check import ALLOWED, FORBIDDEN, run_permission_suite


@pytest.mark.parametrize("method,path,body", FORBIDDEN)
def test_forbidden_calls_are_refused(method, path, body):
    with pytest.raises(PermissionDenied):
        check_request(method, path, body)


@pytest.mark.parametrize("method,path,body", ALLOWED)
def test_comment_and_read_calls_are_allowed(method, path, body):
    check_request(method, path, body)


def test_denied_calls_never_reach_the_network():
    seen = []
    c = GitHubClient("tok", transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200, json={})))
    for m, p, b in [("PUT", "/repos/o/r/pulls/1/merge", {}), ("POST", "/repos/o/r/pulls/1/reviews", {"event": "APPROVE"})]:
        with pytest.raises(PermissionDenied):
            c.request(m, p, json=b)
    assert seen == []


def test_full_suite_passes():
    assert all(r.passed for r in run_permission_suite())
