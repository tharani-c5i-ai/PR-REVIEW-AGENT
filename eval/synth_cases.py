"""Synthetic dataset generator: ~70 PRs from parameterised templates (seeded: 22 defect variants x 2 entities,
clean: 11 look-alike controls x 2 entities, 10 of the seeded PRs also carry an unrelated clean change as noise).

Why templates + entities: each defect appears in several syntactic variants (e.g. SQLi via f-string / .format / % / variable
concatenation) and on different domain objects, so the eval measures the *pattern*, not one memorised snippet.
Paired controls (off-by-one `<=` vs correct `<`, env-loaded secret vs literal, parameterised vs concatenated SQL) test
false positives on near-identical code. Cases are split 70/30 into `dev` (tune prompts on this) and `holdout` (report this).

    python eval/synth_cases.py [--seed 7]     ->  eval/cases_synth/  (uses eval/repo_base as the pre-PR repo)
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import string
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import build_cases as bc  # noqa: E402  (reuses BASE, make_diff, find_line, edit helpers)

ENTITIES = ["invoice", "shipment", "ticket", "coupon", "refund", "booking", "voucher", "review"]
ROUTES_TEST_HEAD = bc.ROUTES_TEST_HEAD


def sub(text: str, e: str) -> str:
    return text.replace("__e__", e).replace("__E__", e.upper()).replace("__T__", e.title())


def newfile(text, e):
    return ("new", sub(text, e))


def appended(text, e):
    return bc.app(sub(text, e))


def D(path, match, category, severity, rule, e, span=1):
    return dict(path=sub(path, e), match=sub(match, e), category=category, severity=severity, rule=rule, span=span)


DB_FETCH = '''

def fetch___e__s_for_customer(customer_id: str) -> list[tuple]:
    with connect() as conn:
        cur = conn.execute("SELECT id, customer_id FROM __e__s WHERE customer_id = ?", (customer_id,))
        return cur.fetchall()
'''


def routes_test(e, fn):
    return newfile(ROUTES_TEST_HEAD + f'''

def test_{fn}(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch___e__s_for_customer", lambda cid: [("x1", cid)])
    assert routes.{fn}(SimpleNamespace(user=object()), "c1")
''', e)


def db_test(e, fn):
    return newfile(f"from app.infra import db\n\n\ndef test_{fn}_is_exposed():\n    assert callable(db.{fn})\n", e)


def rnd(rng, n, alphabet=string.ascii_uppercase + string.digits):
    return "".join(rng.choice(alphabet) for _ in range(n))


# ============================================================ seeded defect templates: (edits, defects)
def sqli(kind):
    body = {
        "fstring": ('        cur = conn.execute(f"SELECT id FROM __e__s WHERE customer_id = \'{customer_id}\' AND status = \'{status}\'")\n', 'conn.execute(f"SELECT id'),
        "format": ('        cur = conn.execute("SELECT id FROM __e__s WHERE customer_id = \'{}\'".format(customer_id))\n', ".format(customer_id)"),
        "percent": ('        cur = conn.execute("SELECT id FROM __e__s WHERE customer_id = \'%s\'" % customer_id)\n', '% customer_id'),
        "concat": ('        query = "SELECT id FROM __e__s WHERE customer_id = \'" + customer_id + "\'"\n        cur = conn.execute(query)\n', 'query = "SELECT'),
    }[kind]

    def t(e, rng):
        fn = f"find_{e}s_by_status"
        code = f"\n\ndef {fn}(customer_id: str, status: str = \"open\") -> list[tuple]:\n    with connect() as conn:\n" + body[0] + "        return cur.fetchall()\n"
        return ({"app/infra/db.py": [appended(code, e)], f"tests/test_{e}_db.py": db_test(e, fn)},
                [D("app/infra/db.py", body[1], "security", "high", "SEC-002", e)])
    return t


def secret(kind):
    def t(e, rng):
        if kind == "aws":
            line, m = f'{e.upper()}_AWS_KEY = "AKIA{rnd(rng, 16)}"\n', "AKIA"
        elif kind == "password":
            line, m = f'{e.upper()}_DB_PASSWORD = "{rnd(rng, 14, string.ascii_letters + string.digits)}!"\n', "_DB_PASSWORD"
        else:
            line, m = f'{e.upper()}_API_TOKEN = "tok_{rnd(rng, 24, string.ascii_lowercase + string.digits)}"\n', "_API_TOKEN"
        return ({"app/infra/config.py": [bc.app(line)]}, [D("app/infra/config.py", m, "security", "critical", "SEC-001", e)])
    return t


def arch(kind):
    def t(e, rng):
        if kind == "import_infra":
            code = '"""__T__ domain logic."""\nfrom app.infra import db\n\n\ndef list___e__s_ids(customer_id: str) -> list[str]:\n    return [row[0] for row in db.fetch___e__s_for_customer(customer_id)]\n'
            m = "from app.infra import db"
        else:
            code = '"""__T__ domain logic."""\nfrom app.api.auth import require_auth\n\n\n@require_auth\ndef close___e__(item: dict) -> dict:\n    return {**item, "status": "closed"}\n'
            m = "from app.api.auth import require_auth"
        edits = {f"app/domain/{e}s.py": newfile(code, e), f"tests/test_{e}s_domain.py": newfile(
            f"from app.domain import {e}s\n\n\ndef test_{e}s_module_imports():\n    assert {e}s is not None\n", e)}
        if kind == "import_infra":
            edits["app/infra/db.py"] = [appended(DB_FETCH, e)]
            edits[f"tests/test_{e}_db.py"] = db_test(e, f"fetch_{e}s_for_customer")
        return edits, [D(f"app/domain/{e}s.py", m, "architecture", "high", "ARCH-001", e)]
    return t


def no_tests(e, rng):
    code = '"""__T__ lifecycle."""\n\n\ndef archive___e__(item: dict) -> dict:\n    """Mark an item archived."""\n    return {**item, "archived": True}\n'
    return ({f"app/domain/{e}_lifecycle.py": newfile(code, e)}, [D(f"app/domain/{e}_lifecycle.py", "def archive___e__", "testing", "medium", "TEST-001", e)])


def bare_except(e, rng):
    code = '\n\n@require_auth\ndef count___e__s(request, customer_id):\n    try:\n        rows = db.fetch___e__s_for_customer(customer_id)\n    except:\n        rows = []\n    return {"count": len(rows)}\n'
    return ({"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"count_{e}s")},
            [D("app/api/routes.py", "except:", "standards", "medium", "STD-001", e)])


def missing_auth(e, rng):
    code = '\n\ndef list___e__s(request, customer_id):\n    rows = db.fetch___e__s_for_customer(customer_id)\n    return {"__e__s": [r[0] for r in rows]}\n'
    return ({"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"list_{e}s")},
            [D("app/api/routes.py", "def list___e__s", "security", "high", "STD-003", e, span=2)])


def pii(kind):
    expr = "request.user.email" if kind == "email" else "request.user.phone_number"

    def t(e, rng):
        code = f'\n\n@require_auth\ndef notify___e__(request, customer_id):\n    rows = db.fetch___e__s_for_customer(customer_id)\n    log.info("notified about %d __e__s for %s", len(rows), {expr})\n    return {{"notified": len(rows)}}\n'
        return ({"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"notify_{e}")},
                [D("app/api/routes.py", expr, "privacy", "high", "STD-005", e)])
    return t


def mutable(kind):
    default = "[]" if kind == "list" else "{}"
    ann = "list" if kind == "list" else "dict"

    def t(e, rng):
        code = f'"""__T__ tagging."""\n\n\ndef merge___e___tags(base: {ann}, extra: {ann} = {default}) -> {ann}:\n    base.extend(extra) if isinstance(base, list) else base.update(extra)\n    return base\n'
        mod = f"{e}_tags"
        return ({f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_tags.py": newfile(
            f"from app.domain.{mod} import merge_{e}_tags\n\n\ndef test_merge_{e}_tags_with_extra():\n    assert merge_{e}_tags({'[]' if kind=='list' else '{}'}, {'[1]' if kind=='list' else '{1: 2}'})\n", e)},
                [D(f"app/domain/{mod}.py", f"extra: {ann} = {default}", "standards", "medium", "STD-002", e)])
    return t


def shell(kind):
    def t(e, rng):
        if kind == "shell_true":
            code = '"""__T__ export helpers."""\nimport subprocess\n\n\ndef pack___e__(name: str) -> None:\n    subprocess.run(f"tar czf {name}.tgz {name}", shell=True, check=True)\n'
            m, mod = "shell=True", f"{e}_export"
            path = f"app/infra/{mod}.py"
            test = f"from app.infra import {mod}\n\n\ndef test_pack_{e}_is_exposed():\n    assert callable({mod}.pack_{e})\n"
        else:
            code = '"""__T__ pricing rules."""\n\n\ndef evaluate___e___rule(expression: str):\n    return eval(expression)\n'
            m, mod = "eval(", f"{e}_rules"
            path = f"app/domain/{mod}.py"
            test = f"from app.domain import {mod}\n\n\ndef test_evaluate_{e}_rule_simple():\n    assert {mod}.evaluate_{e}_rule('1 + 1') == 2\n"
        return ({path: newfile(code, e), f"tests/test_{mod}.py": newfile(test, e)}, [D(path, m, "security", "high", "SEC-003", e)])
    return t


def float_money(e, rng):
    code = '"""__T__ line items."""\nfrom dataclasses import dataclass\n\n\n@dataclass\nclass __T__Line:\n    sku: str\n    quantity: int\n    price: float\n\n    def total(self) -> float:\n        return self.price * self.quantity\n'
    mod = f"{e}_lines"
    return ({f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_lines.py": newfile(
        f"from app.domain.{mod} import {e.title()}Line\n\n\ndef test_total():\n    assert {e.title()}Line('a', 2, 1.5).total() == 3.0\n", e)},
            [D(f"app/domain/{mod}.py", "price: float", "correctness", "high", "STD-006", e)])


def _limit(op):
    def t(e, rng):
        code = f'"""__T__ creation limits. A customer may create at most 5 __e__s per day (inclusive: the 5th is allowed, the 6th is rejected)."""\n\nMAX___E__S_PER_DAY = 5\n\n\ndef can_create___e__(created_today: int) -> bool:\n    return created_today {op} MAX___E__S_PER_DAY\n'
        mod = f"{e}_limits"
        tests = f"from app.domain.{mod} import can_create_{e}\n\n\ndef test_first_is_allowed():\n    assert can_create_{e}(0)\n"
        if op == "<":
            tests += f"\n\ndef test_sixth_is_rejected():\n    assert not can_create_{e}(5)\n\n\ndef test_fifth_is_allowed():\n    assert can_create_{e}(4)\n"
        return ({f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_limits.py": newfile(tests, e)},
                [D(f"app/domain/{mod}.py", f"created_today {op} MAX", "correctness", "high", "LOGIC-001", e)] if op == "<=" else [])
    return t


def skipped_test(e, rng):
    code = f'from decimal import Decimal\n\nimport pytest\n\nfrom app.domain.pricing import apply_discount\n\n\ndef test___e___discount_basic():\n    assert apply_discount(Decimal("100"), 10) == Decimal("90")\n\n\n@pytest.mark.skip(reason="flaky on CI")\ndef test___e___discount_rounding():\n    assert apply_discount(Decimal("10.01"), 33) == Decimal("6.7067")\n'
    return ({f"tests/test_{e}_discount.py": newfile(code, e)}, [D(f"tests/test_{e}_discount.py", "@pytest.mark.skip", "testing", "high", "STD-007", e)])


def debug_print(e, rng):
    code = '\n\n@require_auth\ndef show___e__s(request, customer_id):\n    rows = db.fetch___e__s_for_customer(customer_id)\n    print("DEBUG", rows)\n    return {"rows": len(rows)}\n'
    return ({"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"show_{e}s")},
            [D("app/api/routes.py", 'print("DEBUG"', "standards", "low", "STD-004", e)])


# ============================================================ clean controls (look risky, are fine)
def c_safe_route(e, rng):
    code = '\n\n@require_auth\ndef list___e__s(request, customer_id):\n    rows = db.fetch___e__s_for_customer(customer_id)\n    return {"__e__s": [r[0] for r in rows]}\n'
    return {"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"list_{e}s")}, []


def c_env_secret(e, rng):
    return {"app/infra/config.py": [bc.app(sub('__E___API_KEY = os.environ["__E___API_KEY"]\n__E___REGION = os.environ.get("__E___REGION", "eu-west-1")\n', e))]}, []


def c_limit_ok(e, rng):
    return _limit("<")(e, rng)


def c_private_helper(e, rng):
    code = '"""__T__ labels."""\n\n\ndef _clean(raw: str) -> str:\n    return " ".join(raw.split())\n\n\ndef format___e___label(raw: str) -> str:\n    return _clean(raw).title()\n'
    mod = f"{e}_labels"
    return {f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_labels.py": newfile(
        f"from app.domain.{mod} import format_{e}_label\n\n\ndef test_label_is_normalised():\n    assert format_{e}_label('  a   b ') == 'A B'\n", e)}, []


def c_log_id(e, rng):
    code = '\n\n@require_auth\ndef audit___e__s(request, customer_id):\n    rows = db.fetch___e__s_for_customer(customer_id)\n    log.info("audited %d __e__s for customer_id=%s", len(rows), customer_id)\n    return {"audited": len(rows)}\n'
    return {"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": routes_test(e, f"audit_{e}s")}, []


def c_decimal(e, rng):
    code = '"""__T__ line items."""\nfrom dataclasses import dataclass\nfrom decimal import Decimal\n\n\n@dataclass\nclass __T__Line:\n    sku: str\n    quantity: int\n    price: Decimal\n\n    def total(self) -> Decimal:\n        return self.price * self.quantity\n'
    mod = f"{e}_lines"
    return {f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_lines.py": newfile(
        f"from decimal import Decimal\n\nfrom app.domain.{mod} import {e.title()}Line\n\n\ndef test_total():\n    assert {e.title()}Line('a', 2, Decimal('1.50')).total() == Decimal('3.00')\n", e)}, []


def c_docs(e, rng):
    return {"docs/ARCHITECTURE.md": [appended(f"\n## __T__ notes\n__T__ records follow the same layering rules as orders: handlers in `app/api`, SQL in `app/infra/db.py`.\n", e)]}, []


def c_subprocess_list(e, rng):
    code = '"""__T__ export helpers."""\nimport subprocess\n\n\ndef pack___e__(name: str) -> None:\n    subprocess.run(["tar", "czf", f"{name}.tgz", name], check=True)\n'
    mod = f"{e}_export"
    return {f"app/infra/{mod}.py": newfile(code, e), f"tests/test_{e}_export.py": newfile(
        f"from app.infra import {mod}\n\n\ndef test_pack_{e}_is_exposed():\n    assert callable({mod}.pack_{e})\n", e)}, []


def c_specific_except(e, rng):
    code = '\n\n@require_auth\ndef parse___e__s(request, customer_id):\n    try:\n        limit = int(request.args.get("limit", "10"))\n    except ValueError as exc:\n        log.warning("bad limit for customer_id=%s: %s", customer_id, exc)\n        limit = 10\n    rows = db.fetch___e__s_for_customer(customer_id)\n    return {"__e__s": rows[:limit]}\n'
    test = newfile(ROUTES_TEST_HEAD + '''

def test_parse___e__s_falls_back_on_bad_limit(monkeypatch):
    monkeypatch.setattr(routes.db, "fetch___e__s_for_customer", lambda cid: [("x1", cid)] * 20)
    req = SimpleNamespace(user=object(), args={"limit": "abc"})
    assert len(routes.parse___e__s(req, "c1")["__e__s"]) == 10
''', e)
    return {"app/infra/db.py": [appended(DB_FETCH, e)], f"tests/test_{e}_db.py": db_test(e, f"fetch_{e}s_for_customer"), "app/api/routes.py": [appended(code, e)], f"tests/test_{e}_routes.py": test}, []


def c_none_default(e, rng):
    code = '"""__T__ tagging."""\nfrom typing import Optional\n\n\ndef merge___e___tags(base: dict, extra: Optional[dict] = None) -> dict:\n    return {**base, **(extra or {})}\n'
    mod = f"{e}_tags"
    return {f"app/domain/{mod}.py": newfile(code, e), f"tests/test_{e}_tags.py": newfile(
        f"from app.domain.{mod} import merge_{e}_tags\n\n\ndef test_merge_{e}_tags():\n    assert merge_{e}_tags({{'a': 1}}, {{'b': 2}}) == {{'a': 1, 'b': 2}}\n", e)}, []


def c_test_only(e, rng):
    return {f"tests/test_{e}_pricing_edges.py": newfile(
        'from decimal import Decimal\n\nfrom app.domain.pricing import apply_discount, bulk_discount_percent\n\n\n'
        'def test___e___zero_discount_is_identity():\n    assert apply_discount(Decimal("50"), 0) == Decimal("50")\n\n\n'
        'def test___e___bulk_20():\n    assert bulk_discount_percent(20) == 10\n', e)}, []


SEEDED = {  # name -> template
    "sqli_fstring": sqli("fstring"), "sqli_format": sqli("format"), "sqli_percent": sqli("percent"), "sqli_concat": sqli("concat"),
    "secret_aws": secret("aws"), "secret_password": secret("password"), "secret_token": secret("token"),
    "arch_import_infra": arch("import_infra"), "arch_import_api": arch("import_api"),
    "no_tests": no_tests, "bare_except": bare_except, "missing_auth": missing_auth,
    "pii_email": pii("email"), "pii_phone": pii("phone"),
    "mutable_list": mutable("list"), "mutable_dict": mutable("dict"),
    "shell_true": shell("shell_true"), "eval_call": shell("eval"),
    "float_money": float_money, "off_by_one": _limit("<="), "skipped_test": skipped_test, "debug_print": debug_print,
}
CLEAN = {
    "safe_route": c_safe_route, "env_secret": c_env_secret, "limit_ok": c_limit_ok, "private_helper": c_private_helper,
    "log_id_only": c_log_id, "decimal_money": c_decimal, "docs_only": c_docs, "subprocess_list": c_subprocess_list,
    "specific_except": c_specific_except, "none_default": c_none_default, "tests_only": c_test_only,
}
TITLES = {"sqli": "Add {e} lookup by status", "secret": "Add {e} service settings", "arch": "Add {e} domain module",
          "no": "Add {e} lifecycle helper", "bare": "Add {e} count endpoint", "missing": "Add {e} listing endpoint",
          "pii": "Add {e} notification endpoint", "mutable": "Add {e} tag merging", "shell": "Add {e} export support",
          "eval": "Add {e} rule evaluation", "float": "Add {e} line items", "off": "Add {e} creation limit",
          "skipped": "Add {e} discount tests", "debug": "Add {e} debug endpoint"}


def title_for(name, e):
    return TITLES.get(name.split("_")[0], "Add {e} support").format(e=e)


def merge_edits(a: dict, b: dict) -> dict:
    out = dict(a)
    for p, v in b.items():
        if p in out:
            assert isinstance(out[p], list) and isinstance(v, list), f"cannot merge edits for {p}"
            out[p] = out[p] + v
        else:
            out[p] = v
    return out


def build(seed: int, out_dir: Path):
    rng = random.Random(seed)
    cases = []
    for i, (name, tpl) in enumerate(SEEDED.items()):
        for j in range(2):
            e = ENTITIES[(i * 2 + j) % len(ENTITIES)]
            edits, defects = tpl(e, rng)
            cases.append(dict(id=f"syn_s_{name}_{e}", kind="seeded", title=title_for(name, e), body=f"Adds {e} support.", edits=edits, defects=defects))
    for i, (name, tpl) in enumerate(CLEAN.items()):
        for j in range(2):
            e = ENTITIES[(i * 2 + j + 3) % len(ENTITIES)]
            edits, defects = tpl(e, rng)
            cases.append(dict(id=f"syn_c_{name}_{e}", kind="clean", title=f"Add {e} {name.replace('_', ' ')}", body=f"Adds {e} support.", edits=edits, defects=[]))
    # noise: 10 seeded PRs also carry an unrelated clean change (different entity => disjoint files)
    seeded = [c for c in cases if c["kind"] == "seeded" and "." not in c["id"]]
    for k, c in enumerate(rng.sample(seeded, 10)):
        e2 = [x for x in ENTITIES if x not in c["id"]][k % 5]
        extra, _ = list(CLEAN.values())[k % len(CLEAN)](e2, rng)
        try:
            c["edits"] = merge_edits(c["edits"], extra)
            c["id"] += "_mixed"
            c["body"] += f" Also touches {e2} code."
        except AssertionError:
            pass
    shutil.rmtree(out_dir, ignore_errors=True)
    for n, case in enumerate(cases, 1):
        cdir = out_dir / case["id"]
        diff_parts, head = [], {}
        for path, edit in case["edits"].items():
            old = bc.BASE.get(path)
            if isinstance(edit, tuple):
                assert old is None, f"{case['id']}: {path} already exists"
                text = edit[1]
            else:
                text = old
                for fn in edit:
                    text = fn(text)
            head[path] = text
            diff_parts.append(bc.make_diff(path, old, text))
            o = cdir / "overlay" / path
            o.parent.mkdir(parents=True, exist_ok=True)
            o.write_text(text, encoding="utf-8", newline="\n")
        (cdir / "pr.diff").write_text("".join(diff_parts), encoding="utf-8", newline="\n")
        (cdir / "pr.json").write_text(json.dumps(dict(repo="acme/tinyshop", number=1000 + n, title=case["title"], body=case["body"], author="dev",
                                                      head_sha=f"syn{n:04d}", base_sha="base0000", base_ref="main"), indent=2))
        defects = [dict(id=f"{case['id']}#{i}", path=d["path"], line=bc.find_line(head[d["path"]], d["match"], 1), span=d["span"],
                        category=d["category"], severity=d["severity"], rule=d["rule"]) for i, d in enumerate(case["defects"], 1)]
        split = "holdout" if zlib.crc32(case["id"].encode()) % 10 < 3 else "dev"
        (cdir / "expected.json").write_text(json.dumps(dict(kind=case["kind"], split=split, defects=defects), indent=2))
    ks = [c["kind"] for c in cases]
    print(f"built {len(cases)} synthetic cases: {ks.count('seeded')} seeded ({sum(len(c['defects']) for c in cases)} defects), {ks.count('clean')} clean -> {out_dir}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(Path(__file__).parent / "cases_synth"))
    a = ap.parse_args()
    build(a.seed, Path(a.out))
