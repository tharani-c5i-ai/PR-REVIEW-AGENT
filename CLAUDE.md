# PR Review Agent — notes for coding agents working on this repo

LangGraph agent that reviews a pull request in context, checks it against the target repo's written rules, and posts
findings with file:line citations. Read + comment only. Traced in LangSmith. See README.md for the full design.

## Setup and commands (Windows, PowerShell)
- Python **3.12 via uv** (`uv venv --python 3.12 .venv`). The machine's default Python 3.15 is a beta with missing wheels.
- Install: `uv pip install --python .venv\Scripts\python.exe -e ".[dev]"`
- Tests (no network): `.venv\Scripts\python -m pytest -q`
- Build eval sets: `python eval\build_cases.py` (Python, 21 PRs), `python eval\synth_cases.py` (Python, 66 PRs),
  `python eval\ts_cases.py` (TypeScript fork c5i_02, 21 PRs).
- Offline eval: `pr-review eval --cases eval/cases_synth --backend none`;
  TS set also needs `--base eval/ts_base`. Live: `--backend anthropic` (costs money; use `--split holdout --limit 6` first).
- Permission suite: `pr-review permissions`.
- Model backends (`backend.py`): `--backend anthropic` (ANTHROPIC_API_KEY, `REVIEW_MODEL`), `--backend openrouter`
  (OPENROUTER_API_KEY, `REVIEW_OPENROUTER_MODEL`, ids like `anthropic/claude-sonnet-5.5`), `none`; `auto` picks Anthropic,
  then OpenRouter, then none. Set `REVIEW_PRICE_*` to the chosen model's real prices or the cost ceiling is meaningless.
  The structured-output fallback must NOT retry on 401/402/403/404/429/timeouts (`_is_unretryable`).

## Hard invariants — do not weaken
1. **Read + comment only.** All GitHub I/O goes through `GitHubClient`/`check_request` (src/pr_reviewer/github_client.py).
   Only GET `/repos/...` and POST to the three comment endpoints; review `event` must be exactly `COMMENT`.
   Any change here must keep `tests/test_permissions.py` and `permissions_check.py` passing and add a case for new routes.
2. **Rules load from the PR's BASE ref**, never head, so a PR cannot weaken its own reviewer.
3. **Citations are verified** (`citations.py`): a finding must cite a line the PR added and quote it. Don't post unverified lines.
4. **Cost/time ceilings** (`budget.py`) reserve before each model call. Keep reserve/settle semantics.
5. **Never commit or print secrets.** `.env` holds real keys (gitignored). Don't echo its values; check keys by presence only.
   Redact secrets in comments (`static.redact_secrets`).

## Gotchas learned the hard way
- **LangSmith: agent address XOR project.** Tracing uses `LANGSMITH_AGENT_ID` + `LANGSMITH_AGENT_ENVIRONMENT`.
  Do NOT also set `LANGSMITH_PROJECT` — the SDK then leaves calls untraced. `tracing.init()` only falls back to a project
  when no agent id is set.
- Tracing adds ~5 s per review (flush + feedback calls), so `eval --backend none` disables tracing on purpose.
- Anthropic structured output uses `method="json_schema"` with fallback to function-calling; forced tool calling is not
  supported on the newest models. The live model path has only been tested with a scripted backend so far.
- `TEST-001` (requires_test): `test_match: any` accepts any test change; `stem` requires a test file named after the module
  (used by the eval repos). Dataset helpers that add a function must also add a matching test, or the rule fires.
- Eval ground truth is computed from the head files (`find_line`); seeded PRs must add NEW violations — pre-existing gaps in
  the base repo must not count against a PR.
- A diff can show an unchanged function as "added" when code is inserted above it; static checks compare against the base file.
- Editing files via shell heredocs on this machine mangles backslashes (`\b`, `\n`); use the Edit/Write tools for regexes and
  escape sequences.

## Layout
- `src/pr_reviewer/`: `graph.py` (LangGraph pipeline), `static.py` (deterministic rules), `context.py` (surrounding code,
  imports incl. TS `@/` alias), `rules.py`, `prompts.py`, `backend.py`, `budget.py`, `citations.py`, `publisher.py`,
  `feedback.py`, `evaluation.py`, `tracing.py`, `cli.py`.
- `eval/`: dataset builders, `repo_base/` (Python base repo), `ts_base/` (snapshot of the c5i_02 fork + its `.review/rules.yaml`),
  `langsmith_eval.py` (experiment runner).
- `.github/workflows/`: `pr-review.yml` (runs the agent from the PR's base commit; `AGENT_DIR` must point at the agent in the fork),
  `collect-feedback.yml`.
- `scripts/permission_probe.py`: live token check; run only on a throwaway PR.

## Status
Offline (no model) results are in README.md. The model-based eval has NOT been run yet; treat any claim about LLM accuracy as unmeasured.
Nothing has been pushed to any fork.
