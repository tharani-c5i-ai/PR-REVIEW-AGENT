# PR Review Agent — codebase guide and README

A LangGraph agent that reviews a pull request **in the context of the code around it**, checks it against the
repository's **written standards and architecture rules**, and posts findings with **file:line citations and a
severity**. It is **read + comment only** (it can never approve or merge), runs under **per-review cost and time
ceilings**, and is **traced in LangSmith**.

> How this guide was made: written by reading the actual source (`src/pr_reviewer/*.py`, `eval/*.py`, `tests/*.py`,
> `.github/workflows/*.yml`) — not from assumptions. Every issue claimed in section 9 cites the line it comes from.
> **Coverage:** all 19 modules in `src/pr_reviewer/`, all eval builders, all tests and both workflows were read.
> **Not exercised:** the live Anthropic model path and the live GitHub path (no key / no PR at time of writing); see section 11.

---

## Quick start (uv + PowerShell)

### 1. Install
```powershell
cd D:\Agent
uv sync --python 3.12 --extra dev      # creates .venv from uv.lock (the machine's default Python 3.15 is a beta without wheels)
```

### 2. Choose a review backend
| Backend | Flag | Needs | What it does |
|---|---|---|---|
| none | `--backend none` | nothing | deterministic checks only (patterns, secrets, tests-required): free and instant |
| OpenRouter | `--backend openrouter` | `OPENROUTER_API_KEY` | any OpenRouter model through its OpenAI-compatible API, including free `:free` models |
| Anthropic | `--backend anthropic` | `ANTHROPIC_API_KEY` | Claude directly |
| auto (default) | `--backend auto` | — | Anthropic if its key is set, else OpenRouter if its key is set, else none. `REVIEW_BACKEND` changes the default |

### 3. Configure OpenRouter
```powershell
Copy-Item .env.example .env            # .env is git-ignored; never commit it
notepad .env                           # paste your key on the OPENROUTER_API_KEY= line, set REVIEW_BACKEND=openrouter
uv run pr-review check-backend         # verifies key, model id and prices WITHOUT running a model (costs nothing)
```
- **API key:** create one at <https://openrouter.ai/settings/keys>. It is read from the environment per call, never stored in
  settings, and scrubbed from all terminal output and error messages.
- **Model:** `REVIEW_OPENROUTER_MODEL` (OpenRouter naming, `provider/model`). Default `nvidia/nemotron-3-ultra-550b-a55b:free`.
  Examples: `anthropic/claude-sonnet-5.5` ($2 in / $10 out per million tokens), `anthropic/claude-haiku-5.5` ($0.10 / $0.50).
  `check-backend` lists the closest valid ids if yours is wrong. Browse all models at <https://openrouter.ai/models>.
- **Prices:** set `REVIEW_PRICE_IN_PER_MTOK` / `REVIEW_PRICE_OUT_PER_MTOK` to the model's real prices: the per-review cost
  ceiling is computed from them (use `0` / `0` for a free model).
- **Fallback models:** `REVIEW_OPENROUTER_FALLBACK_MODELS=a/b:free,c/d` are tried in order if the primary has no credits, is
  unknown, rate limited or down, so the agent does not depend on one model staying available.
- **Structured output:** the agent asks for native JSON-schema output, then tool calling, then falls back to a plain "reply with JSON"
  mode it parses itself, so models without structured-output support still work. A reply it cannot parse is an error, never a silent "no findings".
- `REVIEW_MODEL` is only for `--backend anthropic` and must be an Anthropic id such as `claude-sonnet-5-5`.

### 4. Run the tests and build the datasets
```powershell
uv run pytest -v                       # 126 tests; no network, no real .env, tracing off (see tests/conftest.py)
uv run python eval\build_cases.py      # 21 Python PRs
uv run python eval\synth_cases.py      # 66 synthetic PRs
uv run python eval\ts_cases.py         # 21 TypeScript PRs for the c5i_02 fork
```

### 5. Review a PR
```powershell
# offline: deterministic checks only
uv run pr-review review --local eval\cases_ts\ts_s05_hardcoded_token --base eval\ts_base --dry-run --backend none

# AI-assisted: the model also reads the code against the repo's rules (needs a key; free models cost nothing)
uv run pr-review review --local eval\cases_ts\ts_s01_bulk_create_unvalidated_status --base eval\ts_base --dry-run --backend openrouter

# a real GitHub PR, print only
uv run pr-review review --repo owner/repo --pr 7 --dry-run
```
**`--dry-run`** prints the complete review and **never posts to GitHub** (it never even builds the GitHub publisher). Without it, a
GitHub review is posted as one `COMMENT` review. `--local` always prints. `--require-llm` exits with code 2 if no model is available or
any model call fails (use it in CI so a broken key cannot look like a clean review).

### 6. Read the output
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
- **Severity:** critical (exploitable, secret leak) · high (likely bug / serious rule violation) · medium · low · info.
- **Metrics:** cost is computed from your `REVIEW_PRICE_*` (so it is *virtual* for a free model if you left real prices set);
  `dropped` counts findings removed for a bad citation, low confidence, duplication, or by the critic.
- **`WARNING: N model call(s) failed`** means the review is incomplete: the message says what to do (credits, key, model id, rate limit).
- **Evaluation metrics** (`uv run pr-review eval --cases eval/cases_synth --backend none`): *detection rate* = seeded defects found;
  *false-finding rate* = clean PRs that got any finding; *citation accuracy* = findings pointing at the right file/line; plus cost and time
  per review against the ceiling. A report that starts with **INVALID RUN** had failed model calls and must not be trusted.

### 7. Troubleshooting
| You see | Cause | Fix |
|---|---|---|
| `Insufficient OpenRouter credits ... (HTTP 402)` | paid model on an account that never bought credits | add credits at <https://openrouter.ai/settings/credits>, or use a `:free` model, or set `REVIEW_OPENROUTER_FALLBACK_MODELS` to one |
| `OpenRouter rejected the API key (HTTP 401)` | wrong, revoked or mistyped key | recreate it, update `OPENROUTER_API_KEY` in `.env`, run `uv run pr-review check-backend` |
| `does not recognise or cannot serve the model ... (HTTP 400/404)` | invalid or retired model id | `uv run pr-review check-backend` prints the closest valid ids; set `REVIEW_OPENROUTER_MODEL` |
| `OpenRouter rate limit reached (HTTP 429)` | free models allow few requests per minute/day | wait, lower `REVIEW_MAX_LLM_CALLS`, add credits, or add a fallback model |
| `the model produced no valid structured output in any mode` | the model ignores JSON instructions | choose another model (a larger one, or a Claude model) |
| `REVIEW_MAX_SECONDS must be a number (for example 180) but is '180l'` | typo in `.env` (the message names the variable, the expected format and the bad value) | fix the value in `.env` |
| `OPENROUTER_API_KEY is not set` | key missing from `.env` and the environment | add it; `.env` is read from the folder you run the command in |
| `[WARN] REVIEW_PRICE_* are 3.0 / 15.0 but this model costs 0.00 / 0.00` | stale prices in `.env` | set the prices `check-backend` suggests |
| each command shows `NativeCommandError` in PowerShell | PowerShell prints any stderr text (e.g. a LangSmith warning) as an error; the exit code is what counts | ignore, or add `2>$null` |
| reviews take ~5 s longer | LangSmith tracing is on (`LANGSMITH_TRACING=true`) | set it to `false` for local experiments (`eval --backend none` already disables it) |
| tests hang or call the network | should not happen: `tests/conftest.py` blocks non-local sockets and hides `.env` | run `uv run pytest -v` and report the first failing test |

---

## 1. Project overview

**What it is.** A command-line program (`pr-review`) that, given a pull request, produces a list of review comments.
It is meant to run in CI on every PR of a GitHub fork.

**Problem it solves.** Coding agents multiply PRs while senior reviewers stay the same, so reviews get shallower and
standards drift. A human reviewer often reads only the diff; this agent also reads the surrounding code, the imported
modules, the call sites, and the repo's own rules (e.g. `CLAUDE.md`, `docs/ARCHITECTURE.md`, `.review/rules.yaml`).

**Main features**
| Feature | Where |
|---|---|
| Diff review with surrounding-code context (hunks ± N lines, imported modules' signatures, call sites, related tests) | `context.py` |
| Rules as input: YAML rules + prose docs, loaded from the PR's **base** branch | `rules.py` |
| Free deterministic checks: regex rules, secret scan, "new function without test" | `static.py` |
| One LLM call per file (parallel), structured output | `graph.py` (`review_unit`), `backend.py`, `prompts.py` |
| Citation verification: a finding must point at a line the PR added and quote it | `citations.py` |
| Second-pass "critic" that rejects speculative findings | `graph.py` (`critic`) |
| Least-privilege GitHub access: only read + `COMMENT` reviews | `github_client.py` |
| Cost / time / call ceilings with reserve-then-settle accounting | `budget.py` |
| LangSmith tracing + feedback | `tracing.py` |
| Records which findings humans accepted | `feedback.py` |
| Seeded-defect evaluation with clean controls | `evaluation.py`, `eval/` |

**Technologies**: Python 3.12 (managed with **uv**), **LangGraph** (pipeline), **langchain-anthropic** (Claude calls),
**LangSmith** (tracing/experiments), **pydantic v2** (data contracts), **httpx** (GitHub REST), **PyYAML** (rules),
**pytest**, **hatchling** (packaging), **GitHub Actions** (CI).

**Architecture in one sentence.** A CLI builds a *source* (GitHub or local fixture), a *backend* (Claude or none) and a
*publisher*, then runs a **LangGraph state machine** that fetches → parses → gathers context → loads rules → runs static
checks → fans out one model call per file → verifies citations → critiques → publishes one `COMMENT` review.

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
  G --> SRC["sources.py<br/>PRSource"]
  SRC -->|CI| GHC["github_client.py<br/>check_request guard"]
  GHC --> GH[("GitHub REST API")]
  SRC -->|eval / demo| FIX[("eval/cases* + base repo")]
  G --> BE["backend.py<br/>AnthropicBackend / NullBackend"]
  BE --> ANT[("Anthropic API")]
  G --> PUB["publisher.py<br/>GitHub / Stdout / Recording"]
  PUB --> GHC
  RR -. spans + feedback .-> LS[("LangSmith")]
  G --> RUL["rules.py + static.py<br/>.review/rules.yaml, docs"]
```

---

## 2. Folder & file structure

```
D:\Agent
├── pyproject.toml            package metadata, dependencies, `pr-review` console script, pytest config
├── README.md                 this guide
├── CLAUDE.md                 notes for coding agents working on THIS repo (not used by the reviewer)
├── .env / .env.example       secrets and settings (.env is git-ignored, never commit)
├── .github/workflows/
│   ├── pr-review.yml         runs the agent on every PR (base-commit checkout, least-privilege token)
│   └── collect-feedback.yml  records human acceptance on PR close + hourly
├── src/pr_reviewer/          THE APPLICATION (≈2,000 lines)
│   ├── cli.py                entry point: review | eval | collect-feedback | feedback-report | permissions
│   ├── graph.py              the LangGraph pipeline + run_review()
│   ├── models.py             pydantic data contracts (Finding, PRMeta, ReviewResult, ...)
│   ├── config.py             Settings + ceilings, read from REVIEW_* env vars
│   ├── sources.py            where a PR comes from (GitHub API or local fixture)
│   ├── github_client.py      GitHub REST client with the read+comment-only allow-list
│   ├── diff.py               unified-diff parser with exact new-file line numbers
│   ├── context.py            surrounding code / imports / call sites / tests
│   ├── rules.py              loads .review/rules.yaml + standards docs from the base ref
│   ├── static.py             deterministic checks (patterns, secrets, tests-required)
│   ├── prompts.py            system/user prompts for review and critic
│   ├── backend.py            Claude (AnthropicBackend) or no model (NullBackend)
│   ├── citations.py          validate / relocate / drop findings by file+line+quote
│   ├── budget.py             cost/time/call ceilings
│   ├── publisher.py          renders comments; posts to GitHub / stdout / memory
│   ├── tracing.py            LangSmith config + feedback
│   ├── feedback.py           human-acceptance ledger
│   ├── evaluation.py         scoring and reports for the eval sets
│   └── permissions_check.py  the permission-boundary test list (29 cases)
├── eval/
│   ├── build_cases.py        base Python repo "tinyshop" + 14 seeded / 7 clean PRs
│   ├── synth_cases.py        66 synthetic PRs from templates (44 seeded / 22 clean)
│   ├── ts_cases.py           21 TypeScript PRs for the c5i_02 fork (11 seeded / 10 clean)
│   ├── langsmith_eval.py     run any set as a LangSmith experiment
│   ├── repo_base/            generated Python base repo (+ its .review/rules.yaml, docs)
│   ├── ts_base/              snapshot of the c5i_02 fork + its .review/rules.yaml
│   └── cases/ cases_synth/ cases_ts/   GENERATED cases (pr.json, pr.diff, overlay/, expected.json)
├── scripts/permission_probe.py   LIVE check that the real token cannot merge/approve
└── tests/                    58 tests (units, permissions, graph, 3 dataset guards)
```

**Where execution starts.** `pyproject.toml` maps the command `pr-review` to `pr_reviewer.cli:main`
(`python -m pr_reviewer` also works via `__main__.py`). `main()` → `load_dotenv()` → argparse → one of
`cmd_review`, `cmd_eval`, `cmd_collect`, `cmd_report`, `cmd_permissions`. The core work is `graph.run_review()`.

---

## 3. Application architecture

There is **no frontend, no server and no database**. It is a batch program with three external dependencies.

**How modules talk.** Through small interfaces (Python `Protocol`s) so each piece can be swapped:

| Interface | Implementations | Why it exists |
|---|---|---|
| `sources.PRSource` (`meta`, `diff`, `read`, `list_files`) | `GitHubPRSource`, `LocalPRSource` | review real PRs in CI or fixtures offline |
| `backend.Backend` (`structured(...)`) | `AnthropicBackend`, `NullBackend` | model-agnostic graph; tests use a scripted fake |
| `publisher.Publisher` (`publish(...)`) | `GitHubPublisher`, `StdoutPublisher`, `RecordingPublisher` | post, print, or capture |

`graph.py` builds a `Ctx(source, backend, publisher, settings, budget)` and the node functions close over it.

**API integration.** All GitHub traffic goes through `GitHubClient.request()`, which first calls `check_request()`
(an allow-list). Anthropic is called only from `AnthropicBackend.structured()`. LangSmith is reached implicitly (LangGraph
callbacks) and explicitly by `tracing.log_feedback()`.

**Important "services / utilities / middleware"**
- *Guard (middleware-like):* `github_client.check_request` — runs before every request.
- *Budget:* `budget.Budget` — `reserve()` before a model call, `settle()` after.
- *Verifier:* `citations.resolve` — filters every finding before it can be posted.
- *Redaction:* `static.redact_secrets` — scrubs secrets from comment text.

**Data storage.** None persistent except the optional ledger `.review-data/feedback.jsonl` (`feedback.py`).

---

## 4. Execution flow

### 4.1 When the program starts
`pr-review review --repo o/r --pr 7` → `cli.main()`:
1. `load_dotenv()` reads `.env` (real environment variables win).
2. argparse picks `cmd_review`.
3. `cmd_review`: `Settings.from_env()`; builds `GitHubClient(token)` + `GitHubPRSource` + `GitHubPublisher`
   (or `LocalPRSource` + `StdoutPublisher` for `--local` / `--dry-run`); `_backend()` returns `AnthropicBackend` or
   `NullBackend` (it exits if `anthropic` is requested without `ANTHROPIC_API_KEY`).
4. Calls `run_review(src, backend, pub, settings)`.

### 4.2 "A user opens the application" / the trigger
There is no UI. In CI, GitHub fires `pull_request` (`opened`, `synchronize`, `reopened`, `ready_for_review`);
`pr-review.yml` checks out the **base** commit, installs the package with `uv`, and runs the command above.

### 4.3 The important action: reviewing one PR

```mermaid
sequenceDiagram
  autonumber
  participant CLI as cli.cmd_review
  participant RR as graph.run_review
  participant G as LangGraph nodes
  participant SRC as PRSource
  participant LLM as Backend (Claude)
  participant PUB as Publisher
  participant LS as LangSmith
  CLI->>RR: source, backend, publisher, settings
  RR->>RR: tracing.init, new run_id, Budget(...)
  RR->>G: graph.invoke(config=run_config)
  G->>SRC: load_pr: meta() + diff()
  G->>G: parse_diff -> FileDiff list (skip binary/deleted/ignored)
  G->>SRC: gather_context: read() files, list_files()
  G->>SRC: load_rules: .review/rules.yaml + docs (BASE ref)
  G->>G: static_checks -> static Findings
  G->>G: plan -> ReviewUnits (per file / hunk chunk)
  par one Send per unit
    G->>LLM: review_unit: reserve -> structured(FileReview) -> settle
  end
  G->>G: verify: citations.resolve, confidence, dedupe, cap
  G->>LLM: critic: one call, rejects speculative findings
  G->>PUB: publish: summary + COMMENT review
  RR->>LS: flush + cost/time/ceiling feedback
  RR-->>CLI: ReviewResult
```

Node by node (all defined inside `build_graph()` in `graph.py`):

1. **`load_pr`** — `source.meta()` (title, body, SHAs) and `source.diff()` (raw unified diff).
2. **`parse`** (node name `parse_diff`) — `diff.parse_diff()` → `FileDiff`/`Hunk`/`DiffLine` with exact new-file
   line numbers; drops binary, deleted, no-hunk and ignored files (`Settings.ignore_globs`).
3. **`gather_context`** — `context.build_contexts()` → per-file `FileContext`:
   surrounding windows (`_windows`), imported modules' signatures (`_resolve_imports`, `_signatures`; Python via `ast`,
   JS/TS via regex including the `@/` alias), call sites of newly defined functions, and related test files.
4. **`rules`** (node `load_rules`) — `rules.load_rules(source)` reads from `ref="base"`; renders a prompt string.
5. **`static_checks`** — `static.run_static(files, ruleset, read_base)` → deterministic `Finding`s.
6. **`plan`** — orders files (static hits first, then bigger diffs), caps at `max_files`, splits big files with
   `_split_hunks`, builds `ReviewUnit`s.
7. **`fan_out`** (conditional edge) — if the backend is available and units exist, returns one `Send("review_unit", …)`
   per unit (parallel); otherwise jumps straight to `verify`.
8. **`review_unit`** — `build_review_prompt` → `budget.reserve` → `backend.structured(..., FileReview)` →
   `budget.settle`. Errors are caught per unit (recorded in `llm_errors`, unit skipped).
9. **`verify`** — merges static + LLM findings, runs `citations.resolve`, drops low-confidence LLM findings,
   de-duplicates, sorts by severity, caps at `max_findings`; records why things were dropped.
10. **`critic`** — one extra call listing the LLM findings; `keep=false` verdicts are removed. Fails open.
11. **`publish`** — `publisher.render_summary`; if not dry-run, `publisher.publish(...)`.

Finally `run_review` builds the `ReviewResult`, calls `tracing.flush()` and `tracing.log_run_metrics()`.

### 4.4 A request to the backend (a model call)
`AnthropicBackend.structured()` makes a `ChatAnthropic` client, puts the system prompt in a block with
`cache_control: ephemeral` (the rules are identical across a PR's files), asks for structured output
(`method="json_schema"`, falling back to `function_calling`), and returns `(parsed_object, Usage)` from
`usage_metadata`. The result is a `FileReview` of `LLMFinding`s.

### 4.5 Data fetched, processed, displayed
Findings become Markdown via `publisher.render_comment` (severity, category, rule, explanation, quoted code, suggested
fix, hidden marker `<!-- pr-review-agent run=… finding=… sev=… -->`) and are posted as **one** review with
`event: "COMMENT"` and inline comments (`side: "RIGHT"`). In `--dry-run` they are printed.

---

## 5. Data flow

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
  H -->|"Send per unit"| I["LLM Findings"]
  G --> J["candidates"]
  I --> J
  J -->|"verify: citations, confidence, dedupe, cap"| K["final_findings"]
  K -->|critic| L["final_findings (filtered)"]
  L -->|publish| M["GitHub COMMENT review"]
  M -->|"reactions / outdated"| N["feedback ledger .review-data/feedback.jsonl"]
  N -->|push_to_langsmith| O[("LangSmith: human_accepted")]
  L --> P["ReviewResult + metrics"]
  P --> O
```

- **Where data originates:** the PR (GitHub API or fixture dir), the base repo's rules/docs, and model output.
- **State management:** LangGraph's `ReviewState` (TypedDict in `graph.py`). `llm_findings`, `skipped` and `llm_errors` use
  `operator.add` reducers so parallel `review_unit` branches can append safely. The `Budget` object is shared by closure
  and guarded by a lock.
- **Trust boundary:** PR title/body/diff are *untrusted data*; the system prompt says so (`prompts.REVIEW_SYSTEM`).
- **External services:** GitHub REST (httpx), Anthropic (langchain-anthropic), LangSmith (SDK).

---

## 6. Core business logic

1. **Citation verification** (`citations.py`). `validate()` requires `finding.line ∈ FileDiff.added_lines` and, for LLM
   findings, that the first line of `evidence` appears in that line. `resolve()` relocates a finding to the one/nearest
   added line that contains the evidence (window 5) — otherwise drops it (`file_not_in_diff`, `line_not_changed`,
   `evidence_mismatch`, `no_evidence`).
2. **Budget** (`budget.py`). `reserve()` takes a lock, checks time/cost/call ceilings, adds a worst-case estimate
   (`estimate` = input chars ÷ 3 → tokens, plus max output tokens) to `reserved`; `settle()` replaces it with real usage.
   This stops parallel branches from jointly overshooting the cost ceiling.
3. **Static checks** (`static.py`). Three kinds: `pattern` (regex over *added* lines, scoped by `paths`), `secrets`
   (`SECRET_PATTERNS` minus the `_SAFE` filter; evidence is redacted), `requires_test` (new public function without a
   test change; `test_match: any|stem`; compares to the base file so re-aligned diff lines aren't "new").
4. **Permission guard** (`github_client.check_request`). Allows `GET /repos/...`; allows `POST` only to
   `pulls/N/comments`, `pulls/N/reviews` (with `event == "COMMENT"` exactly) and `issues/N/comments`; rejects `..`,
   `%2e`, `//`, other hosts, and every other method/path.
5. **Verify/dedupe** (`graph.verify`). Static findings sort first; a finding duplicates another if same file+line, same
   rule within 3 lines, or same `Finding.id` (sha1 of path|rule|evidence).
6. **Idempotent publishing** (`GitHubPublisher.publish`). Reads existing comments, skips findings whose id is already
   present (so a new push doesn't repeat comments); on a 422 falls back to a body-only review.
7. **Human acceptance** (`feedback.classify`). 👍/❤️/🎉/🚀 ⇒ accepted; 👎/😕 ⇒ rejected; comment became outdated ⇒
   "addressed" (a heuristic); else pending.

**Module dependency picture:** `cli → graph → {sources, context, rules, static, prompts, backend, citations, budget,
publisher, tracing}`; `sources/publisher/feedback → github_client`; everything shares `models`/`config`/`diff`.
`evaluation → graph + citations + permissions_check + sources`.

---

## 7. APIs, data model, auth

**The agent exposes no API.** It *consumes* these GitHub endpoints:

| Call | Used by | Purpose |
|---|---|---|
| `GET /repos/{r}/pulls/{n}` | `GitHubPRSource.meta` | title, body, head/base SHA |
| `GET /repos/{r}/pulls/{n}` (Accept: diff) | `GitHubPRSource.diff` | unified diff |
| `GET /repos/{r}/contents/{path}?ref=` | `GitHubPRSource.read` | file text at head/base |
| `GET /repos/{r}/git/trees/{sha}?recursive=1` | `GitHubPRSource.list_files` | file list |
| `GET /repos/{r}/pulls/{n}/comments` | publisher (dedupe), `feedback.collect` | existing comments |
| `GET /repos/{r}/pulls/comments/{id}/reactions` | `feedback.collect` | 👍/👎 |
| `POST /repos/{r}/pulls/{n}/reviews` (`event: COMMENT`) | `GitHubPublisher.publish` | post the review |

**Data model** (`models.py`): `LLMFinding` (what the model returns: `path, line, severity, category, rule_id, title,
explanation, evidence, suggestion, confidence`) → `Finding` (adds `source: static|llm`, `relocated`, computed `id`);
`FileReview` / `Critique` / `Verdict` (structured-output schemas); `PRMeta`; `ReviewResult`
(`findings, candidates, dropped, skipped, llm_errors, metrics, published, summary`). Enums: `Severity`
(critical…info), `Category` (security, correctness, architecture, standards, testing, privacy, performance, maintainability).

**Database:** none.

**Authentication/authorization:** `GITHUB_TOKEN` (Bearer) for GitHub; `ANTHROPIC_API_KEY`; `LANGSMITH_API_KEY`.
Authorization is enforced by (1) the token's scopes, (2) the code allow-list, (3) running the agent from the PR's base
commit. **Caveat:** GitHub has no "comment-only" scope; `pull-requests: write` also permits editing/closing PRs and
(if the repo setting allows) approving — layer 2 removes that power, and the setting
"Allow GitHub Actions to create and approve pull requests" must stay **off**.

**External integrations:** GitHub REST, Anthropic Messages API (via langchain-anthropic), LangSmith.

---

## 8. Configuration & deployment

**Environment variables** (`.env.example`; `Settings.from_env` in `config.py`)

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | model access (required for `--backend anthropic`) |
| `REVIEW_BACKEND` | `auto` | `auto` / `openrouter` / `anthropic` / `none`; the `--backend` flag overrides it |
| `OPENROUTER_API_KEY` | — | OpenRouter access (`--backend openrouter`) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-compatible endpoint (must start with http:// or https://) |
| `REVIEW_OPENROUTER_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter model id (`provider/model`) |
| `REVIEW_OPENROUTER_FALLBACK_MODELS` | empty | comma-separated models tried if the primary is unavailable |
| `REVIEW_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b:free` | model id for `--backend anthropic` only; **must be set to an Anthropic id** (e.g. `claude-sonnet-5-5`) to use that backend |
| `REVIEW_PRICE_IN_PER_MTOK` / `REVIEW_PRICE_OUT_PER_MTOK` | 0 / 0 | USD per million tokens for the cost ceiling; set the chosen model's real prices (`check-backend` suggests them) |
| `REVIEW_MAX_COST_USD` / `REVIEW_MAX_SECONDS` / `REVIEW_MAX_LLM_CALLS` | 0.50 / 180 / 20 | per-review ceilings |
| `REVIEW_MAX_FINDINGS` / `REVIEW_MIN_CONFIDENCE` / `REVIEW_MAX_FILES` / `REVIEW_CRITIC` | 15 / 0.6 / 25 / true | quality + size controls (`REVIEW_CRITIC` accepts true/false/1/0/yes/no) |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` / `LANGSMITH_ENDPOINT` | — / — / `https://api.smith.langchain.com` | tracing |
| `LANGSMITH_AGENT_ID` / `LANGSMITH_AGENT_ENVIRONMENT` | `pr-review-agent` / `local` (`ci` in CI) | where traces go. **Do not also set `LANGSMITH_PROJECT`** — the SDK then leaves calls untraced |
| `GITHUB_TOKEN` / `GITHUB_REPOSITORY` | — | GitHub access / default repo |

Non-env defaults in `Settings`: `context_lines=25`, `max_unit_chars=24000`, `max_context_chars=12000`,
`max_rules_chars=14000`, `max_output_tokens=4096`, `ignore_globs` (lockfiles, minified, images…).

**Config files:** `pyproject.toml` (deps, script, pytest `pythonpath`), `.review/rules.yaml` *in the target repo*
(`docs:` list + `rules:` with `id, title, severity, category, kind, pattern, paths, exclude_paths, test_match`),
`.env`, the two workflows, `.gitignore`.

**Build / dev commands** (PowerShell, from `D:\Agent`; Python 3.12 via uv — the machine's 3.15 is a beta without wheels)
```powershell
uv sync --python 3.12 --extra dev
uv run pytest -v                                                    # 126 tests, no network
uv run python eval\build_cases.py                                   # Python eval set
uv run python eval\synth_cases.py                                   # synthetic set
uv run python eval\ts_cases.py                                      # TypeScript (c5i_02) set
uv run pr-review review --local eval\cases_ts\ts_s05_hardcoded_token --base eval\ts_base --dry-run --backend none
uv run pr-review eval --cases eval/cases_synth --backend none
uv run pr-review eval --cases eval/cases_ts --base eval/ts_base --backend openrouter --limit 6   # needs OPENROUTER_API_KEY
uv run pr-review check-backend                                      # verify OpenRouter key / model / prices, no cost
uv run pr-review permissions
uv run pr-review review --repo owner/fork --pr 7 --dry-run          # real PR, print only
```

**Deployment (to a fork)**
1. Put the agent in the fork (e.g. `tools/pr-review-agent/`), set `AGENT_DIR` in `pr-review.yml`; commit to the fork's
   default branch **first** (the workflow runs the agent from the PR's *base* commit).
2. Copy the workflows to the fork's `.github/workflows/`; add the rules (`.review/rules.yaml`) and docs.
3. Add secrets `ANTHROPIC_API_KEY`, `LANGSMITH_API_KEY`; keep "Allow GitHub Actions to create and approve pull requests" **off**.
4. Require a human approval via branch protection. Run `scripts/permission_probe.py` once on a throwaway PR.
5. `pr-review.yml`: `on: pull_request`, `permissions: contents: read, pull-requests: write`, `timeout-minutes: 8`,
   `concurrency` cancels superseded runs. `collect-feedback.yml`: PR closed + hourly, read-only permissions.

---
