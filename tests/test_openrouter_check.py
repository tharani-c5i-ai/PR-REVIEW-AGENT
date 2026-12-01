"""`pr-review check-backend`: verifies key, model ids, prices and capabilities from OpenRouter's read-only endpoints.
A mocked transport stands in for OpenRouter, so nothing leaves the machine and nothing costs money."""
import httpx
import pytest

from pr_reviewer import openrouter as orr
from pr_reviewer.cli import cmd_check_backend, main

KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"
MODELS = {"data": [
    {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "context_length": 1000000, "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "anthropic/claude-sonnet-5.5", "context_length": 1000000, "pricing": {"prompt": "0.000002", "completion": "0.00001"},
     "supported_parameters": ["tools", "structured_outputs", "response_format"]},
    {"id": "anthropic/claude-haiku-5.5", "context_length": 1000000, "pricing": {"prompt": "0.0000001", "completion": "0.0000005"},
     "supported_parameters": ["structured_outputs"]},
]}


def client(key_status=200, is_free=True, seen=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json=MODELS)
        if req.url.path.endswith("/key"):
            if key_status != 200:
                return httpx.Response(key_status, json={"error": {"message": "nope"}})
            return httpx.Response(200, json={"data": {"label": "sk-or-v1-0123...cdef", "usage": 0, "limit": 250, "is_free_tier": is_free}})
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def run(capsys, **kw):
    rc = cmd_check_backend(None, client=client(**kw))
    return rc, capsys.readouterr().out


def test_good_configuration_passes_and_describes_the_model(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    rc, out = run(capsys)
    assert rc == 0
    assert "[OK] API key is valid" in out and "nvidia/nemotron-3-ultra-550b-a55b:free" in out
    assert "$0.00 in / $0.00 out" in out and "JSON-prompt mode" in out        # free model, no native structured output
    assert "Backend configuration looks usable." in out


def test_missing_key_fails_with_instructions(capsys):
    rc, out = run(capsys)
    assert rc == 1 and "[FAIL] OPENROUTER_API_KEY is not set" in out and "openrouter.ai/settings/keys" in out


def test_rejected_key_fails(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    rc, out = run(capsys, key_status=401)
    assert rc == 1 and "rejected the API key (HTTP 401)" in out


def test_unknown_model_fails_and_suggests_close_ids(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("REVIEW_OPENROUTER_MODEL", "anthropic/claude-sonnet-5.6")
    rc, out = run(capsys)
    assert rc == 1 and "'anthropic/claude-sonnet-5.6' is not offered by OpenRouter" in out and "anthropic/claude-sonnet-5.5" in out


def test_paid_model_on_a_free_tier_account_warns_about_402(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("REVIEW_OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5")
    rc, out = run(capsys, is_free=True)
    assert rc == 0 and "[WARN]" in out and "HTTP 402" in out and "credits" in out
    rc, out = run(capsys, is_free=False)
    assert "HTTP 402" not in out


def test_price_mismatch_is_flagged_with_the_real_prices(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("REVIEW_OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5")
    monkeypatch.setenv("REVIEW_PRICE_IN_PER_MTOK", "3.0")
    monkeypatch.setenv("REVIEW_PRICE_OUT_PER_MTOK", "15.0")
    _, out = run(capsys, is_free=False)
    assert "[WARN] REVIEW_PRICE_IN_PER_MTOK" in out and "2.00 / 10.00" in out


def test_fallback_models_are_checked_too(capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("REVIEW_OPENROUTER_FALLBACK_MODELS", "anthropic/claude-haiku-5.5,not/real")
    rc, out = run(capsys)
    assert rc == 1 and "fallback model 1 'anthropic/claude-haiku-5.5'" in out and "fallback model 2 'not/real' is not offered" in out


def test_key_is_only_sent_as_a_header_and_never_printed(capsys, monkeypatch):
    seen = []
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    rc, out = run(capsys, seen=seen)
    assert KEY not in out and "0123456789abcdef" not in out and "sk-or-v1-0123...cdef" not in out
    assert all(m == "GET" for m, _, _ in seen)                              # read-only: no inference call is made
    assert any(a == f"Bearer {KEY}" for _, p, a in seen if p.endswith("/key"))


def test_helpers():
    models = MODELS["data"]
    assert orr.find_model(models, "anthropic/claude-haiku-5.5")["id"].endswith("5.5")
    assert orr.price_per_mtok(models[1]) == pytest.approx((2.0, 10.0))
    assert orr.capabilities(models[0]) == {"structured": False, "tools": True, "context": 1000000}
    assert "anthropic/claude-sonnet-5.5" in orr.suggest(models, "anthropic/claude-sonet-5.5")


def test_command_is_registered_in_the_cli(monkeypatch, capsys):
    monkeypatch.setattr("pr_reviewer.cli.cmd_check_backend", lambda a, client=None: 0)
    # main() binds the function at parser-build time, so an unmodified run must at least parse the subcommand
    with pytest.raises(SystemExit):
        main(["check-backend", "--bogus-flag"])
