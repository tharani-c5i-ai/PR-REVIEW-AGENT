"""OpenRouter/Anthropic backends with a FAKE client: structured-output modes, error messages, fallback models,
key handling. Nothing here reaches the network (see conftest.py)."""
import sys
import types

import pytest

from pr_reviewer.backend import (AnthropicBackend, BackendError, NullBackend, OpenRouterBackend, _extract_json,
                                 _is_unretryable, explain_openrouter_error)
from pr_reviewer.cli import _backend
from pr_reviewer.config import Settings
from pr_reviewer.models import FileReview

MODEL = "anthropic/claude-sonnet-5.5"
KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"


class ApiErr(Exception):
    def __init__(self, status, msg="boom"):
        super().__init__(msg)
        self.status_code = status


class FakeChat:
    """Stands in for langchain_openai.ChatOpenAI. Class attributes record what the backend did."""

    calls: list = []        # (model, mode) in order
    behavior: dict = {}     # (model, mode) -> Exception | "unparsed" ; default is success
    prompt_reply = '{"findings": []}'
    init_kwargs: dict = {}
    last_messages: list = []

    def __init__(self, **kw):
        self.model = kw["model"]
        FakeChat.init_kwargs = kw

    def with_structured_output(self, schema, include_raw, method):
        model = self.model

        class Chain:
            def invoke(_, messages):
                FakeChat.calls.append((model, method))
                b = FakeChat.behavior.get((model, method))
                if isinstance(b, Exception):
                    raise b
                raw = types.SimpleNamespace(usage_metadata={"input_tokens": 1200, "output_tokens": 300})
                if b == "unparsed":
                    return {"raw": raw, "parsed": None, "parsing_error": ValueError("not valid")}
                return {"raw": raw, "parsed": schema(), "parsing_error": None}

        return Chain()

    def invoke(self, messages):
        FakeChat.calls.append((self.model, "prompt_json"))
        FakeChat.last_messages = messages
        b = FakeChat.behavior.get((self.model, "prompt_json"))
        if isinstance(b, Exception):
            raise b
        return types.SimpleNamespace(content=FakeChat.prompt_reply, usage_metadata={"input_tokens": 50, "output_tokens": 20})


@pytest.fixture
def fake(monkeypatch):
    FakeChat.calls, FakeChat.behavior, FakeChat.init_kwargs, FakeChat.last_messages = [], {}, {}, []
    FakeChat.prompt_reply = '{"findings": []}'
    monkeypatch.setitem(sys.modules, "langchain_openai", types.SimpleNamespace(ChatOpenAI=FakeChat))
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    return FakeChat


def call(backend=None):
    return (backend or OpenRouterBackend(MODEL)).structured("system", "user", FileReview, max_tokens=500, timeout=30)


# ------------------------------------------------------------------ wiring
def test_call_uses_openai_compatible_api_base_url_model_and_reads_usage(fake):
    parsed, usage = call()
    assert isinstance(parsed, FileReview) and (usage.input_tokens, usage.output_tokens) == (1200, 300)
    kw = fake.init_kwargs
    assert kw["base_url"] == "https://openrouter.ai/api/v1" and kw["model"] == MODEL
    assert kw["max_tokens"] == 500 and kw["timeout"] == 30 and kw["api_key"] == KEY
    assert fake.calls == [(MODEL, "json_schema")]


def test_base_url_and_model_are_configurable(fake):
    call(OpenRouterBackend("meta-llama/llama-4:free", base_url="http://localhost:9999/v1"))
    assert fake.init_kwargs["base_url"] == "http://localhost:9999/v1" and fake.init_kwargs["model"] == "meta-llama/llama-4:free"


def test_key_is_read_per_call_and_never_stored(fake):
    b = OpenRouterBackend(MODEL)
    assert KEY not in repr(vars(b)) and "sk-or" not in b.name


def test_missing_key_is_an_actionable_error(fake, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(BackendError, match="OPENROUTER_API_KEY") as e:
        call()
    assert e.value.kind == "auth"


# ------------------------------------------------------------------ structured-output modes
def test_falls_back_to_tool_calling_and_remembers_the_working_mode(fake):
    fake.behavior[(MODEL, "json_schema")] = ValueError("response_format not supported by this model")
    b = OpenRouterBackend(MODEL)
    call(b)
    call(b)
    assert fake.calls == [(MODEL, "json_schema"), (MODEL, "function_calling"), (MODEL, "function_calling")]


def test_unparsed_reply_is_a_failure_not_silently_no_findings(fake):
    """A model without structured-output support often returns text; that must not look like 'zero findings'."""
    fake.behavior[(MODEL, "json_schema")] = "unparsed"
    fake.behavior[(MODEL, "function_calling")] = "unparsed"
    fake.prompt_reply = ('Sure!\n```json\n{"findings": [{"path": "a.py", "line": 3, "severity": "high", "category": "security", '
                         '"title": "t", "explanation": "e", "evidence": "x", "confidence": 0.9}]}\n```')
    parsed, usage = call()
    assert [m for _, m in fake.calls] == ["json_schema", "function_calling", "prompt_json"]
    assert len(parsed.findings) == 1 and parsed.findings[0].path == "a.py"
    assert (usage.input_tokens, usage.output_tokens) == (50, 20)
    assert "JSON Schema" in fake.last_messages[0]["content"]  # the schema was put in the prompt


def test_all_modes_failing_raises_instead_of_returning_nothing(fake):
    for mode in ("json_schema", "function_calling"):
        fake.behavior[(MODEL, mode)] = "unparsed"
    fake.prompt_reply = "I cannot answer that."
    with pytest.raises(BackendError, match="no valid structured output") as e:
        call()
    assert e.value.kind == "structured"


def test_extract_json_handles_fences_and_prose():
    assert _extract_json('text ```json\n{"a": 1}\n``` more') == '{"a": 1}'
    with pytest.raises(ValueError):
        _extract_json("no object here")


# ------------------------------------------------------------------ error messages
@pytest.mark.parametrize("status,msg,kind,must_contain", [
    (401, "Invalid key", "auth", "OPENROUTER_API_KEY"),
    (402, "Insufficient credits. This account never purchased credits.", "credits", "openrouter.ai/settings/credits"),
    (403, "forbidden", "forbidden", "403"),
    (400, f"{MODEL} is not a valid model ID", "model", "check-backend"),
    (404, "No endpoints found for model", "model", "REVIEW_OPENROUTER_MODEL"),
    (429, "rate limited", "rate_limit", "rate limit"),
    (503, "upstream down", "server", "FALLBACK_MODELS"),
])
def test_error_messages_say_what_to_do(fake, status, msg, kind, must_contain):
    fake.behavior[(MODEL, "json_schema")] = ApiErr(status, msg)
    with pytest.raises(BackendError) as e:
        call()
    assert e.value.kind == kind and must_contain in str(e.value)
    if kind in ("auth", "credits", "forbidden", "model", "rate_limit"):
        assert fake.calls == [(MODEL, "json_schema")]  # no pointless second attempt in another mode


def test_timeout_has_its_own_message(fake):
    class APITimeoutError(Exception):
        pass

    fake.behavior[(MODEL, "json_schema")] = APITimeoutError("timed out")
    with pytest.raises(BackendError) as e:
        call()
    assert e.value.kind == "timeout" and "REVIEW_MAX_SECONDS" in str(e.value)


def test_keys_are_scrubbed_from_error_text(fake):
    fake.behavior[(MODEL, "json_schema")] = ApiErr(401, f"Incorrect API key provided: {KEY}")
    with pytest.raises(BackendError) as e:
        call()
    assert KEY not in str(e.value) and "0123456789abcdef" not in str(e.value)
    assert KEY not in str(explain_openrouter_error(ApiErr(500, f"leaked {KEY}"), MODEL))


def test_unretryable_classifier():
    class APITimeoutError(Exception): ...
    assert _is_unretryable(APITimeoutError()) and not _is_unretryable(ValueError("bad schema"))
    assert _is_unretryable(ApiErr(402)) and _is_unretryable(ApiErr(404, "model not found"))
    assert not _is_unretryable(ApiErr(404, "No endpoints found that support response_format"))  # a mode problem


# ------------------------------------------------------------------ fallback models: no dependence on one model
def test_fallback_model_is_used_when_primary_has_no_credits(fake):
    fake.behavior[(MODEL, "json_schema")] = ApiErr(402, "Insufficient credits")
    parsed, _ = call(OpenRouterBackend(MODEL, fallback_models=("nvidia/nemotron-3-ultra-550b-a55b:free",)))
    assert isinstance(parsed, FileReview)
    assert fake.calls[-1][0] == "nvidia/nemotron-3-ultra-550b-a55b:free"


def test_fallback_is_used_for_an_unknown_primary_model(fake):
    fake.behavior[("no/such-model", "json_schema")] = ApiErr(400, "no/such-model is not a valid model ID")
    parsed, _ = call(OpenRouterBackend("no/such-model", fallback_models=(MODEL,)))
    assert isinstance(parsed, FileReview) and fake.calls[-1][0] == MODEL


def test_bad_key_does_not_try_fallbacks(fake):
    fake.behavior[(MODEL, "json_schema")] = ApiErr(401, "bad key")
    with pytest.raises(BackendError) as e:
        call(OpenRouterBackend(MODEL, fallback_models=("x/y:free",)))
    assert e.value.kind == "auth" and all(m == MODEL for m, _ in fake.calls)


def test_all_models_failing_reports_every_attempt(fake):
    fake.behavior[(MODEL, "json_schema")] = ApiErr(402, "no credits")
    fake.behavior[("x/y:free", "json_schema")] = ApiErr(429, "slow down")
    with pytest.raises(BackendError) as e:
        call(OpenRouterBackend(MODEL, fallback_models=("x/y:free",)))
    text = str(e.value)
    assert "Insufficient OpenRouter credits" in text and "rate limit" in text and "then" in text


# ------------------------------------------------------------------ backend selection in the CLI
def test_auto_prefers_anthropic_then_openrouter_then_none(monkeypatch):
    s = Settings(model="claude-sonnet-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENROUTER_API_KEY", "b")
    assert isinstance(_backend("auto", s), AnthropicBackend)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    b = _backend("auto", s)
    assert isinstance(b, OpenRouterBackend) and b.model == s.openrouter_model
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert isinstance(_backend("auto", s), NullBackend)


def test_backend_comes_from_review_backend_when_flag_is_absent(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "b")
    monkeypatch.setenv("REVIEW_BACKEND", "none")
    assert isinstance(_backend(None, Settings.from_env()), NullBackend)
    monkeypatch.setenv("REVIEW_BACKEND", "openrouter")
    assert isinstance(_backend(None, Settings.from_env()), OpenRouterBackend)


def test_explicit_backends_refuse_without_their_key(monkeypatch):
    for name in ("anthropic", "openrouter"):
        with pytest.raises(SystemExit):
            _backend(name, Settings())
    with pytest.raises(SystemExit):  # --require-llm with nothing available
        _backend("auto", Settings(), require_llm=True)


def test_anthropic_backend_refuses_an_openrouter_style_model_id(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    with pytest.raises(SystemExit, match="REVIEW_MODEL"):
        _backend("anthropic", Settings(model="nvidia/some-model:free"))


def test_openrouter_backend_refuses_a_model_id_without_provider(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "b")
    with pytest.raises(SystemExit, match="provider/model"):
        _backend("openrouter", Settings(openrouter_model="claude-sonnet-5-5"))


def test_settings_feed_model_base_url_and_fallbacks_into_the_backend(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "b")
    monkeypatch.setenv("REVIEW_OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://example.test/api/v1/")
    monkeypatch.setenv("REVIEW_OPENROUTER_FALLBACK_MODELS", "a/b:free, c/d:free")
    b = _backend("openrouter", Settings.from_env())
    assert (b.model, b.base_url, b.fallback_models) == ("anthropic/claude-haiku-5.5", "https://example.test/api/v1", ("a/b:free", "c/d:free"))
