"""Configuration handling: defaults, invalid values, .env loading, secrets never printed, .env.example completeness."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from pr_reviewer.cli import load_dotenv
from pr_reviewer.config import Settings
from pr_reviewer.static import SECRET_PATTERNS

ROOT = Path(__file__).resolve().parents[1]


def fails(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as e:
        Settings.from_env()
    return str(e.value)


# ------------------------------------------------------------------ defaults
def test_defaults_work_when_every_optional_variable_is_missing():
    s = Settings.from_env()
    assert (s.max_cost_usd, s.max_seconds, s.max_llm_calls, s.max_findings, s.min_confidence, s.max_files) == (0.50, 180.0, 20, 15, 0.6, 25)
    assert s.use_critic is True and s.backend == "auto" and s.openrouter_base_url == "https://openrouter.ai/api/v1"
    assert s.openrouter_fallback_models == () and "/" in s.openrouter_model


def test_empty_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("REVIEW_MAX_SECONDS", "")
    monkeypatch.setenv("REVIEW_BACKEND", "  ")
    s = Settings.from_env()
    assert s.max_seconds == 180.0 and s.backend == "auto"


def test_valid_overrides_are_applied(monkeypatch):
    monkeypatch.setenv("REVIEW_MAX_SECONDS", "42.5")
    monkeypatch.setenv("REVIEW_MAX_LLM_CALLS", "3")
    monkeypatch.setenv("REVIEW_CRITIC", "No")
    monkeypatch.setenv("REVIEW_OPENROUTER_FALLBACK_MODELS", "a/b:free, c/d")
    s = Settings.from_env()
    assert (s.max_seconds, s.max_llm_calls, s.use_critic, s.openrouter_fallback_models) == (42.5, 3, False, ("a/b:free", "c/d"))


# ------------------------------------------------------------------ invalid values name the variable and the format
def test_the_original_typo_names_the_variable_and_expected_format(monkeypatch):
    msg = fails(monkeypatch, "REVIEW_MAX_SECONDS", "180l")
    assert "REVIEW_MAX_SECONDS" in msg and "a number" in msg and "180l" in msg and "for example 180" in msg and ".env" in msg


@pytest.mark.parametrize("name,value,expect", [
    ("REVIEW_MAX_LLM_CALLS", "2.5", "a whole number"),
    ("REVIEW_MAX_LLM_CALLS", "0", "between 1"),
    ("REVIEW_MAX_SECONDS", "0", "between 1.0"),
    ("REVIEW_MIN_CONFIDENCE", "1.5", "between 0.0 and 1.0"),
    ("REVIEW_MAX_COST_USD", "-1", "between 0.0"),
    ("REVIEW_PRICE_IN_PER_MTOK", "free", "a number"),
    ("REVIEW_CRITIC", "maybe", "true or false"),
    ("REVIEW_BACKEND", "openai", "one of auto, anthropic, openrouter, none"),
    ("OPENROUTER_BASE_URL", "openrouter.ai/api", "http:// or https://"),
])
def test_invalid_values_are_rejected_with_the_variable_name(monkeypatch, name, value, expect):
    msg = fails(monkeypatch, name, value)
    assert name in msg and expect in msg and repr(value) in msg


# ------------------------------------------------------------------ .env loading and secrets
def test_dotenv_loader_does_not_override_real_environment_and_ignores_comments(tmp_path, monkeypatch, capsys):
    env = tmp_path / "x.env"
    env.write_text('# comment\nREVIEW_MAX_FILES="7"\nOPENROUTER_API_KEY=sk-or-v1-NOT-A-REAL-KEY-123456\nREVIEW_MAX_SECONDS=\nnot a line\n', encoding="utf-8")
    monkeypatch.setenv("REVIEW_MAX_FILES", "99")
    load_dotenv(str(env))
    import os
    assert os.environ["REVIEW_MAX_FILES"] == "99"           # the real environment wins
    assert os.environ["OPENROUTER_API_KEY"].startswith("sk-or-")
    assert "REVIEW_MAX_SECONDS" not in os.environ           # empty values are skipped
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""                  # loading prints nothing, so keys cannot leak


def test_dotenv_missing_file_is_fine(tmp_path):
    load_dotenv(str(tmp_path / "nope.env"))


def test_settings_never_hold_api_keys(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-0123456789abcdef")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-0123456789abcdef")
    assert "0123456789abcdef" not in repr(Settings.from_env())


# ------------------------------------------------------------------ git hygiene
@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs git and a repository")
def test_env_is_git_ignored_and_untracked():
    ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", ".env"])
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", ".env"], capture_output=True)
    assert ignored.returncode == 0, ".env must be listed in .gitignore"
    assert tracked.returncode != 0, ".env must not be tracked by git"


# ------------------------------------------------------------------ .env.example
EXAMPLE = ROOT / ".env.example"


def example_vars():
    out = {}
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)=(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def test_env_example_exists_and_documents_every_supported_variable():
    assert EXAMPLE.exists()
    names = set(example_vars())
    source = (ROOT / "src" / "pr_reviewer" / "config.py").read_text(encoding="utf-8")
    used = set(re.findall(r'"((?:REVIEW|OPENROUTER)_[A-Z_]+)"', source))
    assert used <= names, f"missing from .env.example: {sorted(used - names)}"
    for required in ("OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "REVIEW_OPENROUTER_MODEL", "REVIEW_BACKEND", "REVIEW_MAX_SECONDS",
                     "ANTHROPIC_API_KEY", "LANGSMITH_API_KEY", "LANGSMITH_AGENT_ID", "GITHUB_TOKEN"):
        assert required in names


def test_env_example_contains_placeholders_only_never_secrets():
    text = EXAMPLE.read_text(encoding="utf-8")
    for name, rx in SECRET_PATTERNS:
        assert not rx.search(text), f".env.example looks like it contains a real {name}"
    for key, value in example_vars().items():
        if key.endswith(("_KEY", "_TOKEN")):
            assert value == "", f"{key} must be empty in the template"


def test_env_example_is_a_valid_configuration(monkeypatch):
    for k, v in example_vars().items():
        if v:
            monkeypatch.setenv(k, v)
    s = Settings.from_env()  # the template itself must parse without errors
    assert s.backend == "auto" and s.max_seconds == 180.0 and s.use_critic is True


def test_conftest_isolates_tests_from_the_real_environment_and_network():
    import os
    import socket
    assert not Path(".env").exists()
    assert os.environ["LANGSMITH_TRACING"] == "false" and "OPENROUTER_API_KEY" not in os.environ
    with pytest.raises(RuntimeError, match="network access is disabled"):
        socket.socket().connect(("93.184.216.34", 80))
