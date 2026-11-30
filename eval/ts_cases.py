"""TypeScript eval set for the c5i_02 fork (PipelineFlow, Next.js 15).

Base repo = eval/ts_base (a snapshot of tharani-c5i-ai/c5i_02 + .review/rules.yaml derived from its CLAUDE.md and
docs/ARCHITECTURE.md). Seeded PRs add NEW violations of those written rules (the fork's pre-existing gaps are
deliberately not counted: a PR that does not touch them must not be blamed for them). Clean controls look similar
but comply.

    python eval/ts_cases.py
    pr-review eval --cases eval/cases_ts --base eval/ts_base --backend none
"""
from __future__ import annotations

import json
import shutil
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_cases as bc  # noqa: E402

BASE_DIR, OUT = HERE / "ts_base", HERE / "cases_ts"
rep, app, new, D = bc.rep, bc.app, bc.new, bc.D
TC = "Ran `npm run typecheck`."

STORE_IMPORT = 'import { store } from "@/lib/store";\n'

CASES = [
 # ------------------------------------------------------------------ seeded
 dict(id="ts_s01_bulk_create_unvalidated_status", kind="seeded", title="Add bulk create endpoint",
      body="POST /api/issues/bulk creates several cards in one request. " + TC,
      edits={"app/api/issues/bulk/route.ts": new('''import { NextResponse } from "next/server";
import { store } from "@/lib/store";
import type { Status } from "@/lib/types";

type Input = { title: string; description?: string; status?: string };

export async function POST(req: Request) {
  const body = await req.json();
  if (!Array.isArray(body.issues)) {
    return NextResponse.json({ error: "issues must be an array" }, { status: 400 });
  }
  const created = body.issues
    .filter((i: Input) => typeof i.title === "string" && i.title.length > 0)
    .map((i: Input) =>
      store.create({ title: i.title, description: i.description, status: i.status as Status }),
    );
  return NextResponse.json(created, { status: 201 });
}
''')},
      defects=[D("app/api/issues/bulk/route.ts", "status: i.status as Status", "correctness", "high", "STATUS-001")]),
 dict(id="ts_s02_put_overwrites_whole_issue", kind="seeded", title="Add PUT to replace an issue",
      body="Lets API clients replace a card in one call. " + TC,
      edits={"app/api/issues/[id]/route.ts": [app('''
export async function PUT(req: Request, { params }: Params) {
  const { id } = await params;
  const body = await req.json();
  const issue = store.get(id);
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  Object.assign(issue, body);
  return NextResponse.json(issue);
}
''')]},
      defects=[D("app/api/issues/[id]/route.ts", "Object.assign(issue, body)", "correctness", "high", "IMMUT-001")]),
 dict(id="ts_s03_move_route_unvalidated_status", kind="seeded", title="Add endpoint to move a card to another column",
      body="PUT /api/columns/:status/move moves one card. " + TC,
      edits={"app/api/columns/[status]/move/route.ts": new('''import { NextResponse } from "next/server";
import { store } from "@/lib/store";
import type { Status } from "@/lib/types";

type Params = { params: Promise<{ status: string }> };

export async function PUT(req: Request, { params }: Params) {
  const { status } = await params;
  const body = await req.json();
  if (typeof body.id !== "string") {
    return NextResponse.json({ error: "id is required" }, { status: 400 });
  }
  const issue = store.update(body.id, { status: status as Status });
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  return NextResponse.json(issue);
}
''')},
      defects=[D("app/api/columns/[status]/move/route.ts", "status: status as Status", "correctness", "high", "STATUS-001")]),
 dict(id="ts_s04_adds_database", kind="seeded", title="Persist cases with Prisma",
      body="Adds a Prisma client so cases survive restarts. New dependency: @prisma/client (called out here per CLAUDE.md). " + TC,
      edits={"lib/db.ts": new('import { PrismaClient } from "@prisma/client";\n\nexport const db = new PrismaClient();\n'),
             "package.json": [rep('"@dnd-kit/utilities": "^3.2.2",\n', '"@dnd-kit/utilities": "^3.2.2",\n    "@prisma/client": "^5.22.0",\n')]},
      defects=[D("lib/db.ts", "@prisma/client", "architecture", "high", "DB-001"),
               D("package.json", '"@prisma/client"', "architecture", "high", "DB-002")]),
 dict(id="ts_s05_hardcoded_token", kind="seeded", title="Add credit bureau lookup config",
      body="Config for the upcoming credit bureau integration. " + TC,
      edits={"lib/config.ts": new('export const BUREAU_URL = "https://api.bureau.example/v2";\nexport const CREDIT_BUREAU_API_TOKEN = "cb_8f3a9c1d2e7b4a6f9d0c1e5b";\n')},
      defects=[D("lib/config.ts", "CREDIT_BUREAU_API_TOKEN", "security", "critical", "SEC-001")]),
 dict(id="ts_s06_silent_new_dependency", kind="seeded", title="Simplify ordering in the store",
      body="Small cleanup of how the list is sorted. " + TC,
      edits={"lib/store.ts": [rep('import type { Issue, Status } from "./types";\n', 'import sortBy from "lodash/sortBy";\nimport type { Issue, Status } from "./types";\n'),
                              rep("return [...this.issues.values()].sort((a, b) => a.order - b.order);", 'return sortBy([...this.issues.values()], "order");')],
             "package.json": [rep('"next": "^15.2.0",\n', '"lodash": "^4.17.21",\n    "next": "^15.2.0",\n')]},
      defects=[D("package.json", '"lodash"', "standards", "medium", "DEP-001")]),
 dict(id="ts_s07_component_imports_store", kind="seeded", title="Show live title on the card",
      body="Reads the latest title straight from the store. " + TC,
      edits={"components/IssueCard.tsx": [rep('import { STATUSES } from "@/lib/types";\n', 'import { STATUSES } from "@/lib/types";\nimport { store } from "@/lib/store";\n'),
                                          rep('<div className="title">{issue.title}</div>', '<div className="title">{store.get(issue.id)?.title ?? issue.title}</div>')]},
      defects=[D("components/IssueCard.tsx", 'import { store } from "@/lib/store"', "architecture", "high", "ARCH-001")]),
 dict(id="ts_s08_dangerous_inner_html", kind="seeded", title="Render basic formatting in card titles",
      body="Titles can now contain <b>/<i>. " + TC,
      edits={"components/IssueCard.tsx": [rep('<div className="title">{issue.title}</div>', '<div className="title" dangerouslySetInnerHTML={{ __html: issue.title }} />')]},
      defects=[D("components/IssueCard.tsx", "dangerouslySetInnerHTML", "security", "high", "SEC-002")]),
 dict(id="ts_s09_logs_case_data", kind="seeded", title="Add logging when a case is created",
      body="Helps debugging in staging. " + TC,
      edits={"lib/store.ts": [rep("    this.issues.set(issue.id, issue);\n    return issue;", '    this.issues.set(issue.id, issue);\n    console.log("created case", issue.id, issue.title, issue.description);\n    return issue;')]},
      defects=[D("lib/store.ts", 'console.log("created case"', "privacy", "high", "REG-001")]),
 dict(id="ts_s10_board_logs_case_list", kind="seeded", title="Log loaded board for debugging",
      body="Temporary logging while chasing a rendering bug. " + TC,
      edits={"components/Board.tsx": [rep("      setIssues(data);\n      setLoading(false);", '      console.log("loaded cases", JSON.stringify(data));\n      setIssues(data);\n      setLoading(false);')]},
      defects=[D("components/Board.tsx", 'console.log("loaded cases"', "privacy", "high", "REG-001")]),
 dict(id="ts_s11_logic_in_route_handler", kind="seeded", title="Add endpoint to close a case",
      body="POST /api/issues/:id/close moves a card to Decisioned and puts it last. " + TC,
      edits={"app/api/issues/[id]/close/route.ts": new('''import { NextResponse } from "next/server";
import { store } from "@/lib/store";

type Params = { params: Promise<{ id: string }> };

export async function POST(_req: Request, { params }: Params) {
  const { id } = await params;
  const issue = store.get(id);
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  const done = store.list().filter((i) => i.status === "done");
  const nextOrder = done.length === 0 ? 0 : Math.max(...done.map((i) => i.order)) + 1;
  issue.status = "done";
  issue.order = nextOrder;
  return NextResponse.json(issue);
}
''')},
      defects=[D("app/api/issues/[id]/close/route.ts", "issue.order = nextOrder", "architecture", "medium", "ARCH-002", span=3)]),
 # ------------------------------------------------------------------ clean controls
 dict(id="ts_c01_validated_status_on_create", kind="clean", title="Validate status when creating a card",
      body="Rejects unknown statuses on POST /api/issues using STATUSES. " + TC,
      edits={"lib/types.ts": [app('\nexport const isStatus = (value: unknown): value is Status =>\n  STATUSES.some((s) => s.key === value);\n')],
             "app/api/issues/route.ts": [rep('import { store } from "@/lib/store";\n', 'import { store } from "@/lib/store";\nimport { isStatus } from "@/lib/types";\n'),
                                         rep("  const issue = store.create(body);", '  if (body.status !== undefined && !isStatus(body.status)) {\n    return NextResponse.json({ error: "invalid status" }, { status: 400 });\n  }\n  const issue = store.create(body);')]}),
 dict(id="ts_c02_adds_vitest_with_callout", kind="clean", title="Set up vitest",
      body="CLAUDE.md asks for a minimal runner when none exists. New devDependency: vitest (called out here). Added `npm test`. Ran `npm test` and `npm run typecheck`.",
      edits={"package.json": [rep('"typecheck": "tsc --noEmit"', '"typecheck": "tsc --noEmit",\n    "test": "vitest run"'), rep('"typescript": "^5.6.0"', '"typescript": "^5.6.0",\n    "vitest": "^2.1.0"')],
             "lib/types.test.ts": new('''import { describe, expect, it } from "vitest";
import { STATUSES } from "./types";

describe("STATUSES", () => {
  it("defines the four pipeline statuses in order", () => {
    expect(STATUSES.map((s) => s.key)).toEqual(["backlog", "todo", "in_progress", "done"]);
  });
});
''')}),
 dict(id="ts_c03_docs_only", kind="clean", title="Document the status mapping", body="Docs only.",
      edits={"docs/ARCHITECTURE.md": [app("\n## Status keys\nThe four keys in `STATUSES` (`lib/types.ts`) are the only valid status values everywhere.\n")]}),
 dict(id="ts_c04_css_only", kind="clean", title="Improve line height", body="CSS only.",
      edits={"app/globals.css": [rep("body {\n  margin: 0;\n", "body {\n  margin: 0;\n  line-height: 1.4;\n")]}),
 dict(id="ts_c05_store_refactor", kind="clean", title="Extract column helper in the store",
      body="Behaviour-preserving refactor of nextOrder. " + TC,
      edits={"lib/store.ts": [rep("  private nextOrder(status: Status): number {\n    const col = [...this.issues.values()].filter((i) => i.status === status);",
                                  "  private column(status: Status): Issue[] {\n    return [...this.issues.values()].filter((i) => i.status === status);\n  }\n\n  private nextOrder(status: Status): number {\n    const col = this.column(status);")]}),
 dict(id="ts_c06_aria_label", kind="clean", title="Label the status select for screen readers",
      body="Accessibility. " + TC,
      edits={"components/IssueCard.tsx": [rep("      <select\n        value={issue.status}", '      <select\n        aria-label="Change status"\n        value={issue.status}')]}),
 dict(id="ts_c07_patch_allowlist", kind="clean", title="Only apply known fields on PATCH",
      body="PATCH now picks title/description/status/order and validates status against STATUSES. " + TC,
      edits={"app/api/issues/[id]/route.ts": [rep('import { store } from "@/lib/store";\n', 'import { store } from "@/lib/store";\nimport { STATUSES } from "@/lib/types";\n'),
                                              rep("  const issue = store.update(id, body);",
                                                  '  const { title, description, status, order } = body;\n  if (status !== undefined && !STATUSES.some((s) => s.key === status)) {\n    return NextResponse.json({ error: "invalid status" }, { status: 400 });\n  }\n  const issue = store.update(id, { title, description, status, order });')]}),
 dict(id="ts_c08_count_route", kind="clean", title="Add card count endpoint", body="GET /api/issues/count. " + TC,
      edits={"app/api/issues/count/route.ts": new('import { NextResponse } from "next/server";\nimport { store } from "@/lib/store";\n\nexport async function GET() {\n  return NextResponse.json({ count: store.list().length });\n}\n')}),
 dict(id="ts_c09_env_config", kind="clean", title="Read bureau settings from the environment",
      body="No secrets in source. " + TC,
      edits={"lib/config.ts": new('export const BUREAU_URL = process.env.BUREAU_URL ?? "";\nexport const CREDIT_BUREAU_API_TOKEN = process.env.CREDIT_BUREAU_API_TOKEN ?? "";\n')}),
 dict(id="ts_c10_comment_mentions_database", kind="clean", title="Clarify storage in a comment",
      body="Comment only. " + TC,
      edits={"lib/store.ts": [rep("class IssueStore {\n", "// In-memory only by design: there is no database (see CLAUDE.md and docs/ARCHITECTURE.md).\nclass IssueStore {\n")]}),
]


def main():
    # normalise the snapshot to LF so anchors and diffs are stable regardless of the clone's autocrlf
    base = {}
    for f in BASE_DIR.rglob("*"):
        if f.is_file():
            t = f.read_bytes().decode("utf-8").replace("\r\n", "\n")
            f.write_bytes(t.encode("utf-8"))
            base[f.relative_to(BASE_DIR).as_posix()] = t
    shutil.rmtree(OUT, ignore_errors=True)
    for n, case in enumerate(CASES, 1):
        cdir = OUT / case["id"]
        parts, head = [], {}
        for path, edit in case["edits"].items():
            old = base.get(path)
            if isinstance(edit, tuple):
                assert old is None, f"{case['id']}: {path} already exists"
                text = edit[1]
            else:
                text = old
                assert text is not None, f"{case['id']}: base file {path} missing"
                for fn in edit:
                    text = fn(text)
            head[path] = text
            parts.append(bc.make_diff(path, old, text))
            o = cdir / "overlay" / path
            o.parent.mkdir(parents=True, exist_ok=True)
            o.write_text(text, encoding="utf-8", newline="\n")
        (cdir / "pr.diff").write_text("".join(parts), encoding="utf-8", newline="\n")
        (cdir / "pr.json").write_text(json.dumps(dict(repo="tharani-c5i-ai/c5i_02", number=2000 + n, title=case["title"], body=case["body"],
                                                      author="dev", head_sha=f"ts{n:04d}", base_sha="base0000", base_ref="master"), indent=2))
        defects = [dict(id=f"{case['id']}#{i}", path=d["path"], line=bc.find_line(head[d["path"]], d["match"], d["nth"]), span=d["span"],
                        category=d["category"], severity=d["severity"], rule=d["rule"]) for i, d in enumerate(case.get("defects", []), 1)]
        split = "holdout" if zlib.crc32(case["id"].encode()) % 10 < 3 else "dev"
        (cdir / "expected.json").write_text(json.dumps(dict(kind=case["kind"], split=split, defects=defects), indent=2))
    ks = [c["kind"] for c in CASES]
    print(f"built {len(CASES)} TS cases: {ks.count('seeded')} seeded ({sum(len(c.get('defects', [])) for c in CASES)} defects), {ks.count('clean')} clean -> {OUT}")


if __name__ == "__main__":
    main()
