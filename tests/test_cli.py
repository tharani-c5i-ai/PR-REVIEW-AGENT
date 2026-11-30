"""CLI behaviour that the demo and CI depend on."""
from pathlib import Path

import pytest

from pr_reviewer.cli import main
from pr_reviewer.config import Settings

ROOT = Path(__file__).resolve().parents[1]
CASE, BASE = ROOT / "eval" / "cases_ts" / "ts_s05_hardcoded_token", ROOT / "eval" / "ts_base"
pytestmark = pytest.mark.skipif(not CASE.exists(), reason="run `python eval/ts_cases.py` first")


@pytest.fixture(autouse=True)
def isolated_from_dotenv(tmp_path, monkeypatch):
    """main() loads ./.env; run from an empty dir and force tracing off so tests never read real keys or hit the network."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")


def test_dry_run_actually_prints_the_findings(capsys):
    rc = main(["review", "--local", str(CASE), "--base", str(BASE), "--dry-run", "--backend", "none"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "lib/config.ts" in out and "SEC-001" in out and "CRITICAL" in out
    assert "cb_8f3a9c1d2e7b4a6f9d0c1e5b" not in out  # the secret is masked in what is printed


def test_local_without_dry_run_also_prints(capsys):
    main(["review", "--local", str(CASE), "--base", str(BASE), "--backend", "none"])
    assert "SEC-001" in capsys.readouterr().out


def test_bad_number_in_env_names_the_variable(monkeypatch):
    monkeypatch.setenv("REVIEW_MAX_SECONDS", "180l")
    with pytest.raises(SystemExit) as e:
        Settings.from_env()
    assert "REVIEW_MAX_SECONDS" in str(e.value) and "180l" in str(e.value)
