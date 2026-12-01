# PR Review Agent

A [LangGraph](https://langchain-ai.github.io/langgraph/) agent that reviews a pull request **in the context of the code around it**,
checks it against the repository's **written standards and architecture rules**, and reports findings with **file and line
citations and a severity**. It runs in CI (or from your terminal), is **read + comment only** (it can never approve or merge),
holds a **cost and time ceiling per review**, and is **traced in [LangSmith](https://smith.langchain.com)**.

- **Context-aware:** reads the surrounding lines, imported modules, call sites and related tests, not just the diff.
- **Rule-driven:** rules come from the target repo itself (`.review/rules.yaml`, `CLAUDE.md`, architecture docs), always read from the PR's *base* branch so a PR cannot weaken its own reviewer.
- **Trustworthy findings:** every finding must cite a line the PR added and quote it; unverifiable findings are dropped, and a second pass removes speculative ones.
- **Model-flexible:** free deterministic checks, plus any model through OpenRouter or Anthropic directly.
- **Measured:** a seeded-defect evaluation with clean controls reports what it catches and what it flags wrongly.

> **Status:** the deterministic layer, safety guard, evaluation harness and tooling are built and tested (124 offline tests).
> The model layer has been exercised in **one live run** only, so its accuracy is **not yet measured**. Nothing is deployed to a
> fork yet. See [Status and limitations](#status-and-limitations).

---

## Contents
[Quick start](#quick-start) · [Backends and OpenRouter](#backends-and-openrouter) · [Using it](#using-it) ·
[Configuration](#configuration) · [How it works](#how-it-works) · [Safety model](#safety-model) · [Evaluation](#evaluation) ·
[Deploy to a fork](#deploy-to-a-fork-ci) · [Human acceptance](#human-acceptance) · [Troubleshooting](#troubleshooting) ·
[Project layout](#project-layout) · [Architecture reference](#architecture-reference) · [Status and limitations](#status-and-limitations)

---

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and PowerShell. Python 3.12 is used (the machine's default Python 3.15 is a beta without wheels).

```powershell
cd D:\Agent
uv sync --python 3.12 --extra dev          # creates .venv from uv.lock
uv run pytest -q                           # 124 tests; no network, no real .env, tracing off
```

Try it with **no API key** (deterministic checks only, free and instant):
```powershell
uv run python eval\ts_cases.py             # only needed if eval\cases_ts is missing
uv run pr-review review --local eval\cases_ts\ts_s05_hardcoded_token --base eval\ts_base --dry-run --backend none
```

Now with a model (needs a key, see [Backends and OpenRouter](#backends-and-openrouter); free models cost nothing):
```powershell
notepad .env                               # creates .env if missing (git-ignored, never commit it); see the lines below
uv run pr-review check-backend             # verifies key, model id and prices without running a model
uv run pr-review review --local eval\cases_ts\ts_s01_bulk_create_unvalidated_status --base eval\ts_base --dry-run --backend openrouter
```
Minimum `.env` for OpenRouter (add your own key; the full list of settings is in [Configuration](#configuration)):
```
OPENROUTER_API_KEY=<your OpenRouter key>
REVIEW_BACKEND=openrouter
REVIEW_OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
```

---

## Backends and OpenRouter

| Backend | Flag | Needs | What it does |
|---|---|---|---|
| none | `--backend none` | nothing | deterministic checks only (patterns, secrets, tests-required) |
| OpenRouter | `--backend openrouter` | `OPENROUTER_API_KEY` | any OpenRouter model through its OpenAI-compatible API, including free `:free` models |
| Anthropic | `--backend anthropic` | `ANTHROPIC_API_KEY` | Claude directly |
| auto (default) | `--backend auto` | not applicable | Anthropic if its key is set, else OpenRouter if its key is set, else none. `REVIEW_BACKEND` changes the default |

**OpenRouter setup**
1. Create a key at <https://openrouter.ai/settings/keys> and put it on the `OPENROUTER_API_KEY=` line of `.env`.
   The key is read from the environment per call, never stored in settings, and scrubbed from all output and error messages.
2. Choose a model with `REVIEW_OPENROUTER_MODEL` (OpenRouter naming, `provider/model`). Default: `nvidia/nemotron-3-ultra-550b-a55b:free`.
   Examples: `anthropic/claude-sonnet-5.5` ($2 in / $10 out per million tokens), `anthropic/claude-haiku-5.5` ($0.10 / $0.50).
   Browse <https://openrouter.ai/models>. Paid models need credits (<https://openrouter.ai/settings/credits>); free models are rate limited.
3. Set `REVIEW_PRICE_IN_PER_MTOK` / `REVIEW_PRICE_OUT_PER_MTOK` to the model's real prices (`0` / `0` for a free model). The cost
   ceiling is computed from them.
4. Run `uv run pr-review check-backend`. It checks the key, that each model id exists (suggesting close matches if not), prices, whether
   the model supports structured output, and warns about stale prices or a paid model on a free-tier account. It runs no model, so it costs nothing.

**Not depending on one model.** `REVIEW_OPENROUTER_FALLBACK_MODELS=a/b:free,c/d` are tried in order if the primary has no credits, is
unknown, rate limited or down. Structured output is requested in three modes (native JSON schema, tool calling, then a plain
"reply with JSON" prompt the agent parses itself), so models without structured-output support still work. A reply that cannot be
parsed is an error, never a silent "no findings".

`REVIEW_MODEL` applies only to `--backend anthropic` and must be an Anthropic id such as `claude-sonnet-5-5`.

---

## Using it

```powershell
# a local fixture PR, printed (no GitHub)
uv run pr-review review --local eval\cases_ts\ts_s05_hardcoded_token --base eval\ts_base --dry-run --backend none

# a real GitHub PR: print only, or post a COMMENT review
uv run pr-review review --repo owner/repo --pr 7 --dry-run
uv run pr-review review --repo owner/repo --pr 7 --require-llm

# score the agent on an evaluation set
uv run pr-review eval --cases eval/cases_synth --backend none

# other
uv run pr-review check-backend          # verify the OpenRouter setup
uv run pr-review permissions            # offline permission-boundary tests
uv run pr-review collect-feedback --repo owner/repo --pr 7
uv run pr-review feedback-report
```

- **`--dry-run`** prints the complete review and **never posts to GitHub** (the GitHub publisher is not even created). `--local` always prints.
  Without `--dry-run`, a GitHub review is posted as one `COMMENT` review; re-running does not duplicate comments.
- **`--require-llm`** exits with code 2 if no model key is set or any model call fails. Use it in CI so a broken key cannot look like a clean review.
- **`--backend`** overrides `REVIEW_BACKEND` for one command.

**Reading the output**
```
PR review: tharani-c5i-ai/c5i_02#2005 - Add credit bureau lookup config
Mode: deterministic checks only (no model)            <- which backend actually ran
Nothing was posted to GitHub.

Result: 1 finding(s): 1 critical                       <- or "NO FINDINGS - nothing to report."

[CRITICAL] lib/config.ts:2   security | SEC-001       <- severity, file:line, category | rule id
  Possible hard-coded secret (credential assignment)
  Why:  ...explanation...
  Code: export const CREDIT_BUREAU_API_TOKEN = "***REDACTED***";   <- secrets are masked
  Fix:  ...suggestion (model findings)...

Metrics: cost $0.0000 of $0.50 | time 1.8s of 180s | model calls 0 | tokens 0 in / 0 out | dropped 0
```
- **Severity:** critical (exploitable, secret leak) · high (likely bug or serious rule violation) · medium · low · info.
- **Metrics:** cost is computed from your `REVIEW_PRICE_*`, so it is *virtual* for a free model if real prices are still set.
  `dropped` counts findings removed for a bad citation, low confidence, duplication, or by the critic.
- **`WARNING: N model call(s) failed`** means the review is incomplete; the message says what to fix.
- The same text goes to stdout; machine-readable metrics JSON goes to stderr.

---

## Configuration

Settings come from environment variables, optionally loaded from `.env` in the folder you run from (real environment variables win).
The table below lists every supported variable. **An invalid value stops the program with the variable
name, the expected format, an example and the bad value** (for example `REVIEW_MAX_SECONDS must be a number (for example 180) but is '180l'`).
Missing optional variables use the defaults below.

| Variable | Default | Meaning |
|---|---|---|
| `REVIEW_BACKEND` | `auto` | `auto` / `openrouter` / `anthropic` / `none` |
| `OPENROUTER_API_KEY` | none | OpenRouter access |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-compatible endpoint (http:// or https://) |
| `REVIEW_OPENROUTER_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b:free` | model id (`provider/model`) |
| `REVIEW_OPENROUTER_FALLBACK_MODELS` | empty | comma-separated fallbacks |
| `ANTHROPIC_API_KEY` / `REVIEW_MODEL` | none / see note | Anthropic access / its model id. The default `REVIEW_MODEL` is an OpenRouter-style id, so set it to a Claude id (e.g. `claude-sonnet-5-5`) to use `--backend anthropic` |
| `REVIEW_PRICE_IN_PER_MTOK` / `REVIEW_PRICE_OUT_PER_MTOK` | 0 / 0 | USD per million tokens, for the cost ceiling |
| `REVIEW_MAX_COST_USD` / `REVIEW_MAX_SECONDS` / `REVIEW_MAX_LLM_CALLS` | 0.50 / 180 / 20 | per-review ceilings |
| `REVIEW_MAX_FINDINGS` / `REVIEW_MIN_CONFIDENCE` / `REVIEW_MAX_FILES` | 15 / 0.6 / 25 | quality and size controls |
| `REVIEW_CRITIC` | `true` | second-pass critic (true/false/1/0/yes/no) |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` / `LANGSMITH_ENDPOINT` | none / none / `https://api.smith.langchain.com` | tracing |
| `LANGSMITH_AGENT_ID` / `LANGSMITH_AGENT_ENVIRONMENT` | `pr-review-agent` / `local` (`ci` in CI) | where traces go. **Do not also set `LANGSMITH_PROJECT`**: the SDK then leaves calls untraced |
| `GITHUB_TOKEN` / `GITHUB_REPOSITORY` | none | GitHub access / default repo |

Other defaults (`config.py`): `context_lines=25`, `max_unit_chars=24000`, `max_context_chars=12000`, `max_rules_chars=14000`,
`max_output_tokens=4096`, and `ignore_globs` (lockfiles, minified files, images).

**Rules live in the repository being reviewed**, in `.review/rules.yaml` plus any docs it lists (for example `CLAUDE.md`,
`docs/ARCHITECTURE.md`). A rule has `id, title, severity, category, kind, pattern, paths, exclude_paths, test_match`. Kinds:
`pattern` (regex over added lines), `secrets`, `requires_test`, and `llm` (judged by the model reading the diff against the docs).
Examples: `eval/repo_base/.review/rules.yaml` (Python) and `eval/ts_base/.review/rules.yaml` (the c5i_02 fork).

---

## How it works

```mermaid
flowchart LR
  subgraph Triggers
    CI["GitHub Actions<br/>pr-review.yml"]
    DEV["Developer terminal<br/>pr-review ..."]
  end
  CI --> CLI
  DEV --> CLI
  CLI["cli.py<br/>main / cmd_review"] --> RR["graph.py<br/>run_review"]
  RR --> G["LangGraph pipeline<br/>build_graph"]
  G --> SRC["sources.py<br/>GitHub / local PR"]
  SRC -->|CI| GHC["github_client.py<br/>check_request guard"]
  GHC --> GH[("GitHub REST API")]
  SRC -->|eval / demo| FIX[("eval/cases* + base repo")]
  G --> BE["backend.py<br/>OpenRouter / Anthropic / none"]
  BE --> LLM[("OpenRouter or Anthropic API")]
  G --> PUB["publisher.py<br/>GitHub / terminal / memory"]
  PUB --> GHC
  RR -. spans + feedback .-> LS[("LangSmith")]
  G --> RUL["rules.py + static.py<br/>.review/rules.yaml, docs"]
```

The pipeline (`build_graph()` in `graph.py`; each step is a traced span in LangSmith):

1. **load_pr**: PR metadata and the raw unified diff from the source.
2. **parse_diff**: files, hunks and exact new-file line numbers; binary, deleted and ignored files are skipped.
3. **gather_context**: surrounding code, signatures of imported modules (Python via `ast`, JS/TS via regex including the `@/` alias), call sites of new functions, related tests.
4. **load_rules**: `.review/rules.yaml` and docs, read from the **base** ref.
5. **static_checks**: free, deterministic findings (patterns, secrets, "new function without a test").
6. **plan**: order files (static hits first), cap at `REVIEW_MAX_FILES`, split large files into units.
7. **review_unit** (one parallel call per unit when a model is available): prompt with rules and context, reserve budget, call the backend for structured output, settle actual usage. A failing call is recorded in `llm_errors`; other units continue.
8. **verify**: merge static and model findings, verify each citation, drop low-confidence and duplicate findings, sort by severity, cap at `REVIEW_MAX_FINDINGS`.
9. **critic**: one extra call rejects speculative findings (fails open).
10. **publish**: print (dry-run / local) or post one `COMMENT` review to GitHub; then metrics go to LangSmith.

---

## Safety model

**It can read and comment. It cannot approve or merge.** Three independent layers:

1. **Token:** the workflow grants `contents: read` and `pull-requests: write` only. No `contents: write`, so no merge or push.
2. **Code:** every GitHub call passes `github_client.check_request`, an allow-list. Only `GET /repos/...` and `POST` to the comment endpoints pass; a review `event` must be exactly `COMMENT`. Merge, approve, request-changes, dismiss, edit, delete, labels, refs, GraphQL, other hosts and path tricks raise `PermissionDenied` before any network call (29 tests, `uv run pr-review permissions`).
3. **Workflow:** the agent runs from the PR's **base** commit on `pull_request` (not `pull_request_target`), so PR code cannot change the reviewer or reach secrets.

*Caveat:* GitHub has no comment-only scope, so `pull-requests: write` also permits editing or closing PRs. Layer 2 removes that power. Keep
the repository setting "Allow GitHub Actions to create and approve pull requests" **off**.
`scripts/permission_probe.py` checks a real token against a real PR (its merge probe uses a bogus `sha`, so nothing merges).

Other safeguards: PR text is treated as untrusted data in prompts; secrets are masked in everything printed or posted; the model is
given no tools.

---

## Evaluation

Three sets of pull requests with **seeded defects** and **clean controls** (clean PRs that look risky but are fine). Ground-truth lines are
computed from the head files, and seeded PRs add *new* violations only.

```powershell
uv run python eval\build_cases.py          # 21 Python PRs   (14 seeded, 7 clean)
uv run python eval\synth_cases.py          # 66 synthetic    (44 seeded, 22 clean; dev/holdout split)
uv run python eval\ts_cases.py             # 21 TypeScript   (11 seeded, 10 clean) for the c5i_02 fork
uv run pr-review eval --cases eval/cases_synth --backend none
uv run pr-review eval --cases eval/cases_ts --base eval/ts_base --backend openrouter --limit 6
```

**Metrics:** *detection rate* (seeded defects found); *false-finding rate* (clean PRs with any finding); *precision*; *citation accuracy*
(findings that point at the right file and line); cost and time per review against the ceiling; permission-boundary pass rate.
`--limit` takes a mixed seeded/clean sample. A report that opens with **INVALID RUN** had failed model calls and must not be trusted.

**Offline results (no model, deterministic checks only), re-measured:**

| Set | Seeded defects found | False findings on clean PRs | Citation and line accuracy |
|---|---|---|---|
| Python (hand-built) | 9 of 15 (60%) | 0 of 7 | 100% |
| Synthetic | 30 of 44 (68.2%) | 0 of 22 | 100% |
| TypeScript (c5i_02 fork) | 5 of 12 (41.7%) | 0 of 10 | 100% |

The defects the deterministic layer cannot catch (missing auth, logging regulated data, unvalidated status values, off-by-one against
the docs, a silent new dependency, logic inside a route handler) are what the **model** has to catch without adding false findings.
Tests guard these floors (`tests/test_synthetic_dataset.py`, `tests/test_typescript_dataset.py`).

**Live model:** one run of the free `nvidia/nemotron-3-ultra-550b-a55b:free` model on one synthetic TypeScript PR made 2 calls with no
errors and found the status-validation defect at the right file and line. That is a smoke test, **not an accuracy measurement**.

To run a set as a LangSmith experiment: `uv run python eval\langsmith_eval.py --cases cases_synth --backend openrouter --prefix v1`.

---

## Deploy to a fork (CI)

*Not yet exercised on a real fork.* Steps:

1. Put the agent in the fork (for example `tools/pr-review-agent/`, leaving out `.env`, `.venv`, `eval/` and `tests/`) and set `AGENT_DIR` in
   `pr-review.yml`. **Commit it to the fork's default branch first**: the workflow runs the agent from the PR's base commit.
2. Add `.review/rules.yaml` and the standards docs to the fork, and copy `.github/workflows/pr-review.yml` and `collect-feedback.yml`.
3. Edit `pr-review.yml` for your backend. As shipped it passes `ANTHROPIC_API_KEY`; for OpenRouter replace that line with
   `OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}` and add `REVIEW_BACKEND: openrouter`.
4. Add the repository secrets (`OPENROUTER_API_KEY` or `ANTHROPIC_API_KEY`, and `LANGSMITH_API_KEY`). Forks have Actions disabled by default, so enable them on the Actions tab.
5. Keep "Allow GitHub Actions to create and approve pull requests" **off**, and require a human approval with branch protection.
6. Run `scripts/permission_probe.py` once against a throwaway PR.

`pr-review.yml` triggers on `pull_request` (opened, synchronize, reopened, ready for review), has `timeout-minutes: 8`, cancels superseded
runs, and runs `pr-review review --require-llm`. `collect-feedback.yml` runs when a PR closes and hourly, with read-only permissions.

---

## Human acceptance

`uv run pr-review collect-feedback --repo owner/repo --pr N` reads the bot's comments and records each finding as **accepted**
(👍 ❤️ 🎉 🚀), **rejected** (👎 😕), **addressed** (the comment became outdated because the cited line changed, a heuristic), or
**pending**, into `.review-data/feedback.jsonl` and, when tracing is on, LangSmith (`human_accepted`). `feedback-report` prints the
acceptance rate overall and by severity.

---

## Troubleshooting

| You see | Cause | Fix |
|---|---|---|
| `Insufficient OpenRouter credits ... (HTTP 402)` | paid model on an account that never bought credits | add credits, use a `:free` model, or set `REVIEW_OPENROUTER_FALLBACK_MODELS` |
| `OpenRouter rejected the API key (HTTP 401)` | wrong, revoked or mistyped key | recreate it, update `.env`, run `uv run pr-review check-backend` |
| `does not recognise or cannot serve the model ... (HTTP 400/404)` | invalid or retired model id | `check-backend` prints the closest valid ids; set `REVIEW_OPENROUTER_MODEL` |
| `OpenRouter rate limit reached (HTTP 429)` | free models allow few requests per minute and day | wait, lower `REVIEW_MAX_LLM_CALLS`, add credits, or add a fallback model |
| `the model produced no valid structured output in any mode` | the model ignores JSON instructions | choose a larger model or a Claude model |
| `REVIEW_MAX_SECONDS must be a number ... but is '180l'` | typo in `.env` | fix the value; the message names the variable |
| `OPENROUTER_API_KEY is not set` | key missing from `.env` and the environment | add it; `.env` is read from the folder you run in |
| `REVIEW_MODEL is '...', an OpenRouter-style id` (with `--backend anthropic`) | `REVIEW_MODEL` still holds the default | set it to a Claude id such as `claude-sonnet-5-5` |
| `[WARN] REVIEW_PRICE_* are 3.0 / 15.0 but this model costs 0.00 / 0.00` | stale prices in `.env` | set the prices `check-backend` suggests |
| `NativeCommandError` printed by PowerShell | PowerShell shows any stderr text (such as a LangSmith warning) as an error | the exit code is what counts; add `2>$null` to hide it |
| reviews take about 5 s longer | LangSmith tracing is on | set `LANGSMITH_TRACING=false` for local experiments (`eval --backend none` already does) |

---

## Project layout

```
pyproject.toml, uv.lock        package, dependencies, the `pr-review` console script
CLAUDE.md                      notes for coding agents working on THIS repo (not used by the reviewer)
.github/workflows/             pr-review.yml, collect-feedback.yml
scripts/permission_probe.py    live check that a real token cannot merge or approve
src/pr_reviewer/
  cli.py                       entry point: review | eval | check-backend | collect-feedback | feedback-report | permissions
  graph.py                     the LangGraph pipeline and run_review()
  models.py                    pydantic data contracts (Finding, PRMeta, ReviewResult, ...)
  config.py                    Settings and ceilings, validated REVIEW_* / OPENROUTER_* variables
  sources.py                   where a PR comes from: GitHub API or local fixture
  github_client.py             GitHub REST client with the read + comment-only allow-list
  diff.py                      unified-diff parser with exact new-file line numbers
  context.py                   surrounding code, imports, call sites, related tests
  rules.py                     loads .review/rules.yaml and docs from the base ref
  static.py                    deterministic checks and secret redaction
  prompts.py                   review and critic prompts
  backend.py                   OpenRouter / Anthropic / none backends, structured-output modes, error messages
  openrouter.py                read-only OpenRouter key and model-catalog helpers (used by check-backend)
  citations.py                 validate, relocate or drop findings by file, line and quote
  budget.py                    cost, time and call ceilings
  publisher.py                 terminal renderer, GitHub COMMENT publisher, in-memory recorder
  tracing.py                   LangSmith configuration and feedback
  feedback.py                  human-acceptance ledger
  evaluation.py                scoring and reports
  permissions_check.py         the permission-boundary test list (29 cases)
eval/                          dataset builders (build_cases, synth_cases, ts_cases), langsmith_eval.py,
                               repo_base/ and ts_base/ (base repos + their rules), generated cases_*/ folders
tests/                         124 tests; conftest.py blocks network, hides .env and keys, disables tracing
```

---

## Architecture reference

**Interfaces.** Each external piece sits behind a small `Protocol`, so it can be swapped and faked in tests:

| Interface | Implementations |
|---|---|
| `sources.PRSource` (`meta`, `diff`, `read`, `list_files`) | `GitHubPRSource`, `LocalPRSource` |
| `backend.Backend` (`structured(...)`) | `OpenRouterBackend`, `AnthropicBackend`, `NullBackend` |
| `publisher.Publisher` (`publish(...)`) | `GitHubPublisher`, `StdoutPublisher`, `RecordingPublisher` |

`graph.py` builds a `Ctx(source, backend, publisher, settings, budget)`; node functions close over it. `ReviewState` is a `TypedDict`;
`llm_findings`, `skipped` and `llm_errors` use `operator.add` reducers so parallel `review_unit` branches can append safely.

**Data flow**
```mermaid
flowchart TD
  A["GitHub PR / local case"] -->|"meta(), diff()"| B["raw unified diff + PRMeta"]
  B -->|parse_diff| C["FileDiff[] (hunks, added_lines)"]
  A -->|"read(), list_files()"| D["FileContext[] (windows, imports, usages, tests)"]
  A -->|"read(ref=base)"| E["RuleSet (rules.yaml + docs)"]
  C --> F["static_checks"]
  E --> F
  F --> G["static Findings"]
  C --> H["ReviewUnits"]
  D --> H
  E --> H
  H -->|"Send per unit"| I["model Findings"]
  G --> J["candidates"]
  I --> J
  J -->|"verify: citations, confidence, dedupe, cap"| K["final_findings"]
  K -->|critic| L["final_findings (filtered)"]
  L -->|publish| M["terminal / GitHub COMMENT review"]
  M -->|"reactions, outdated"| N["feedback ledger"]
  N -->|push_to_langsmith| O[("LangSmith: human_accepted")]
  L --> P["ReviewResult + metrics"]
  P --> O
```

**Core logic**
- **Citations** (`citations.py`): a finding is valid only if its line is an added line of that file and, for model findings, the first line
  of its `evidence` appears on that line. `resolve()` relocates a wrong line to the nearest added line containing the evidence, otherwise drops it.
- **Budget** (`budget.py`): `reserve()` (under a lock) checks time, cost and call ceilings and holds a worst-case estimate before a call;
  `settle()` replaces it with real usage. Parallel branches therefore cannot jointly overshoot the cost ceiling.
- **Static checks** (`static.py`): `pattern` rules run on added lines; `secrets` uses `SECRET_PATTERNS` (AWS, GitHub, Slack, OpenRouter/Anthropic,
  LangSmith, generic credential assignments) minus a safe-value filter; `requires_test` flags new public functions without a test
  (`test_match: any` or `stem`) and compares against the base file so re-aligned diff lines are not "new".
- **Structured output** (`backend.py`): modes `json_schema`, `function_calling`, `prompt_json`, with the working mode remembered per model.
  Auth, credit, rate-limit, unknown-model and server errors stop immediately with an actionable `BackendError` instead of trying other modes.
- **Idempotent publishing** (`GitHubPublisher`): existing comments carry a hidden marker with the finding id; findings already posted are skipped.

**GitHub endpoints used**

| Call | Used by |
|---|---|
| `GET /repos/{r}/pulls/{n}` (JSON and diff) | PR metadata and diff |
| `GET /repos/{r}/contents/{path}?ref=` | file text at head or base |
| `GET /repos/{r}/git/trees/{sha}?recursive=1` | file list |
| `GET /repos/{r}/pulls/{n}/comments`, `GET .../pulls/comments/{id}/reactions` | de-duplication, acceptance feedback |
| `POST /repos/{r}/pulls/{n}/reviews` (`event: COMMENT`) | the only write |

**Data model** (`models.py`): `LLMFinding` (what the model returns: path, line, severity, category, rule_id, title, explanation, evidence,
suggestion, confidence) → `Finding` (adds `source: static|llm`, `relocated`, computed `id`); `FileReview`, `Critique`, `Verdict` (output schemas);
`PRMeta`; `ReviewResult`. There is no database.

---

## Status and limitations

**Verified**
- 124 offline tests pass; the permission suite passes 29 of 29; the three offline evaluations give the numbers above.
- The OpenRouter key authenticates, `check-backend` validates the configured model against the live catalog, and one live free-model review worked.
- Dry-run prints findings and never posts (tested, including against a mocked GitHub that records every request).

**Not yet verified**
- Model accuracy over the evaluation sets, and the effect of the critic. Paid models: the account is on OpenRouter's free tier, which returned HTTP 402 for Claude.
- A real PR on a fork, the CI workflow, the live permission probe, feedback collection on a real PR, and how traces look in the LangSmith UI.
- `AnthropicBackend` has no automated test of its own call path.

**Known limitations** (each traces to the code)
- The time ceiling is soft: a model call can retry within its timeout (`max_retries=2`).
- Cost uses configured prices and token counts only; cache pricing is not modelled, and the cost is virtual for free models.
- On GitHub, context gathering can issue many file reads (up to 80 per changed file, uncached; `context.py`).
- Import resolution is Python/JS/TS-oriented; other languages rely on surrounding lines and rules. Very large PRs may exceed GitHub's diff API limits.
- LangSmith feedback is created with `run_id` only, which LangSmith has deprecated; it still works but will need updating.
- PR title and body are interpolated into prompts (mitigated by the untrusted-data instruction, no tools, and the comment-only guard).
- The feedback ledger is rewritten whole, so two concurrent jobs could lose an update.
- The evaluation sets are synthetic; label some real PRs from your fork before trusting the numbers.
- Free models are slow (about 50 seconds for one two-call review in the live test) and rate limited.

For contributor and coding-agent conventions, see `CLAUDE.md`.
