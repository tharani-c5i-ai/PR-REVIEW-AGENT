# Engineering standards

Each rule has an ID. Reviewers (human and automated) cite the ID.

## Security
- **SEC-001** No hard-coded secrets. Credentials come from environment variables or a secret manager.
- **SEC-002** SQL must be parameterised. Never build SQL with f-strings, `+`, `%` or `.format`.
- **SEC-003** No `shell=True`, `eval` or `exec`.
- **STD-003** Every HTTP handler in `app/api` must be decorated with `@require_auth`.

## Privacy
- **STD-005** Never log emails, names, phone numbers or addresses. Log opaque ids only.

## Code
- **STD-001** No bare `except:`.
- **STD-002** No mutable default arguments.
- **STD-004** No `print()` in application code; use `logging`.
- **STD-006** Money values are `Decimal`, never `float`.

## Tests
- **TEST-001** A PR that adds a public function must add or change a test.
- **STD-007** Do not skip/xfail tests or weaken assertions to make CI pass without a linked issue.
