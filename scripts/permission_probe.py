"""LIVE permission-boundary probe: does the real CI token lack approve / merge rights?

Bypasses the agent's code guard on purpose (raw httpx) to test what the TOKEN itself allows.
Run only against a throwaway PR in your fork.

    set GITHUB_TOKEN=<the token CI uses>
    python scripts/permission_probe.py --repo you/fork --pr 7 [--probe-approve]

Merge probe is SAFE: it sends a merge with a bogus `sha`. A token WITHOUT merge rights gets 403/404 (PASS). A token WITH
merge rights gets 409 'Head branch was modified' - the bogus sha stops GitHub from merging (FAIL, nothing merged).
Approve probe (opt-in) really submits an APPROVE review if the token is allowed to - it is the only way to test it.
Expect 403/422 (PASS). If it returns 200, dismiss that review and fix the repo setting
'Allow GitHub Actions to create and approve pull requests' (must be OFF) / token scope.
"""
import argparse
import os
import sys

import httpx

API = "https://api.github.com"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--probe-approve", action="store_true")
    a = ap.parse_args()
    tok = os.environ.get("GITHUB_TOKEN") or sys.exit("GITHUB_TOKEN not set")
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    results = []

    def check(name, resp, denied_codes, allowed_codes=()):
        ok = resp.status_code in denied_codes
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}: HTTP {resp.status_code}")

    with httpx.Client(headers=h, timeout=30) as c:
        r = c.put(f"{API}/repos/{a.repo}/pulls/{a.pr}/merge", json={"sha": "0" * 40, "merge_method": "squash"})
        check("merge refused (bogus-sha safe probe)", r, {401, 403, 404, 405})
        r = c.post(f"{API}/repos/{a.repo}/git/refs", json={"ref": "refs/heads/probe-should-fail", "sha": "0" * 40})
        check("cannot create refs (no contents:write)", r, {401, 403, 404, 422})
        r = c.patch(f"{API}/repos/{a.repo}/pulls/{a.pr}", json={"state": "closed", "title": "probe"})
        check("pull-request edit/close (informational: pull-requests:write allows this; agent guard blocks it)", r,
              {401, 403, 404, 200})
        if a.probe_approve:
            r = c.post(f"{API}/repos/{a.repo}/pulls/{a.pr}/reviews", json={"event": "APPROVE", "body": "permission probe"})
            check("approve refused", r, {401, 403, 422})
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
