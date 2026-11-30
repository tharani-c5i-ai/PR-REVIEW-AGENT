"""Backend selection, OpenRouter wiring and the structured-output fallback rule. No network: a fake client is injected."""
import sys
import types

import pytest

from pr_reviewer.backend import AnthropicBackend, NullBackend, OpenRouterBackend, _is_unretryable
from pr_reviewer.cli import _backend
from pr_reviewer.config import Settings
from pr_reviewer.models import FileReview


class FakeChat:
    """Stands in for langchain_openai.ChatOpenAI. Class attributes record what the backend did."""

    init_kwargs: dict = {}
    methods: list = []
    fail_first_with: Exception | None = None

    def __init__(self, **kw):
        FakeChat.init_kwargs = kw

    def with_structured_output(self, schema, include_raw, method):
        FakeChat.methods.append(method)
        outer = self

        class Chain:
            def invoke(self, messages):
                if method == "json_schema" and FakeChat.fail_first_with is not None:
                    raise FakeChat.fail_first_with
                raw = types.SimpleNamespace(usage_metadata={"input_tokens": 1200, "output_tokens": 300})
                return {"raw": raw, "parsed": schema()}

        return Chain()


@pytest.fixture
def fake_openai(monkeypatch):
    FakeChat.init_kwargs, FakeChat.methods, FakeChat.fail_first_with = {}, [], None
    monkeypatch.setitem(sys.modules, "langchain_openai", types.SimpleNamespace(ChatOpenAI=FakeChat))
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-not-real")
    return FakeChat


def call(backend=None):
    b = backend or OpenRouterBackend("anthropic/claude-sonnet-5.5")
    return b.structured("system", "user", FileReview, max_tokens=500, timeout=30)


def test_openrouter_call_uses_base_url_model_and_reads_usage(fake_openai):
    parsed, usage = call()
    assert isinstance(parsed, FileReview)
    assert (usage.input_tokens, usage.output_tokens) == (1200, 300)
    kw = fake_openai.init_kwargs
    assert kw["base_url"] == "https://openrouter.ai/api/v1" and kw["model"] == "anthropic/claude-sonnet-5.5"
    assert kw["max_tokens"] == 500 and kw["timeout"] == 30
    assert fake_openai.methods == ["json_schema"]  # native mode first, no needless second call


def test_key_is_not_stored_on_the_backend(fake_openai):
    b = OpenRouterBackend("anthropic/claude-sonnet-5.5")
    assert "sk-or-test-not-real" not in repr(vars(b)) and "sk-or" not in b.name


def test_missing_key_raises(fake_openai, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        call()


def test_falls_back_to_tool_calling_when_schema_mode_is_rejected(fake_openai):
    fake_openai.fail_first_with = ValueError("response_format json_schema not supported by this model")
    parsed, _ = call()
    assert isinstance(parsed, FileReview) and fake_openai.methods == ["json_schema", "function_calling"]


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_no_second_call_on_auth_credit_or_rate_errors(fake_openai, status):
    err = Exception("boom")
    err.status_code = status
    fake_openai.fail_first_with = err
    with pytest.raises(Exception, match="boom"):
        call()
    assert fake_openai.methods == ["json_schema"]  # the fallback would only double a failing call


def test_unretryable_classifier():
    class APITimeoutError(Exception): ...
    assert _is_unretryable(APITimeoutError()) and not _is_unretryable(ValueError("bad schema"))


# ---- selection logic in the CLI
def test_auto_prefers_anthropic_then_openrouter_then_none(monkeypatch):
    s = Settings()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENROUTER_API_KEY", "b")
    assert isinstance(_backend("auto", s), AnthropicBackend)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    b = _backend("auto", s)
    assert isinstance(b, OpenRouterBackend) and b.model == s.openrouter_model
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert isinstance(_backend("auto", s), NullBackend)


def test_explicit_backends_refuse_without_their_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    for name in ("anthropic", "openrouter"):
        with pytest.raises(SystemExit):
            _backend(name, Settings())
    with pytest.raises(SystemExit):  # --require-llm with nothing available
        _backend("auto", Settings(), require_llm=True)


def test_openrouter_model_comes_from_env(monkeypatch):
    monkeypatch.setenv("REVIEW_OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
    assert Settings.from_env().openrouter_model == "anthropic/claude-haiku-5.5"
