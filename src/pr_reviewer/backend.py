"""LLM backends behind one tiny interface so the graph is model-agnostic and testable offline.

  NullBackend        no model: deterministic checks only
  AnthropicBackend   Claude directly (ANTHROPIC_API_KEY)
  OpenRouterBackend  any model through OpenRouter's OpenAI-compatible API (OPENROUTER_API_KEY)

Structured output is requested in up to three modes, so the agent does not depend on any one model's feature set:
  json_schema       native schema-constrained output
  function_calling  tool calling
  prompt_json       plain completion told to reply with JSON, parsed and validated locally (works on any chat model)
A reply that parses to nothing is a FAILURE of that mode (never silently "no findings").
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Optional, Protocol, Sequence, Type, TypeVar

from pydantic import BaseModel

from pr_reviewer.budget import Usage
from pr_reviewer.static import redact_secrets

T = TypeVar("T", bound=BaseModel)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
ALL_MODES = ("json_schema", "function_calling", "prompt_json")


class Backend(Protocol):
    name: str
    available: bool

    def structured(self, system: str, user: str, schema: Type[T], *, max_tokens: int, timeout: float) -> tuple[Optional[T], Usage]: ...


class BackendError(RuntimeError):
    """A model call failed in a way the user can act on. `kind` is machine-readable (auth, credits, model, ...)."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


class NullBackend:
    """No model: only deterministic checks run. Used for the offline baseline and when no API key is set."""

    name = "none"
    available = False

    def structured(self, system, user, schema, *, max_tokens, timeout):  # pragma: no cover
        raise RuntimeError("NullBackend cannot call a model")


# ---------------------------------------------------------------------------------------------- helpers
def _status(e: Exception) -> Optional[int]:
    s = getattr(e, "status_code", None)
    if s is None:
        s = getattr(getattr(e, "response", None), "status_code", None)
    return s if isinstance(s, int) else None


def _is_unretryable(e: Exception) -> bool:
    """Errors where trying another output mode cannot help: bad/missing key, no credits, permission, rate limit,
    timeout, connection, unknown model. (A 404 that names endpoints/parameters is a *mode* problem, so it is retryable.)"""
    status = _status(e)
    text = str(e).lower()
    if status in (400, 404):
        if any(w in text for w in ("response_format", "parameter", "tool", "structured", "json_schema")):
            return False  # the model/endpoint cannot do this OUTPUT MODE: another mode may work
        if "model" in text and any(w in text for w in ("not a valid", "not found", "no endpoints", "does not exist", "invalid", "unknown")):
            return True   # the model id itself is wrong: every mode would fail the same way
        return status == 404
    if status in (401, 402, 403, 429) or (status is not None and status >= 500):
        return True  # key, credits, permission, rate limit, provider outage: another output mode cannot help
    n = type(e).__name__.lower()
    return any(s in n for s in ("timeout", "auth", "permission", "ratelimit", "connection"))


def _usage(raw: Any) -> Usage:
    um = getattr(raw, "usage_metadata", None) or {}
    return Usage(int(um.get("input_tokens", 0)), int(um.get("output_tokens", 0)))


def _extract_json(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    a, b = text.find("{"), text.rfind("}")
    if a == -1 or b < a:
        raise ValueError("no JSON object found in the model reply")
    return text[a : b + 1]


def _message_text(msg: Any) -> str:
    c = getattr(msg, "content", msg)
    if isinstance(c, str):
        return c
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in c)


def _prompt_json(llm: Any, messages: list, schema: Type[T]) -> tuple[T, Usage]:
    """No provider features needed: ask for JSON in the prompt, then parse and validate it ourselves."""
    extra = ("\n\nReply with ONLY one JSON object matching this JSON Schema. No prose, no code fences:\n"
             + json.dumps(schema.model_json_schema()))
    first = dict(messages[0])
    first["content"] = (first["content"] if isinstance(first["content"], str) else _message_text(first["content"])) + extra
    msg = llm.invoke([first, *messages[1:]])
    return schema.model_validate_json(_extract_json(_message_text(msg))), _usage(msg)


def _run_modes(llm: Any, messages: list, schema: Type[T], modes: Sequence[str]) -> tuple[str, T, Usage]:
    """Try each output mode until one yields a valid object. Unretryable errors (auth, credits...) stop immediately."""
    last: Optional[Exception] = None
    for mode in modes:
        try:
            if mode == "prompt_json":
                parsed, usage = _prompt_json(llm, messages, schema)
            else:
                out = llm.with_structured_output(schema, include_raw=True, method=mode).invoke(messages)
                parsed, usage = out.get("parsed"), _usage(out.get("raw"))
                if parsed is None:
                    raise ValueError(f"model returned no valid structured output ({out.get('parsing_error')})")
        except Exception as e:
            if _is_unretryable(e):
                raise
            last = e
            continue
        return mode, parsed, usage
    raise BackendError(
        f"the model produced no valid structured output in any mode (last error: {type(last).__name__}: {str(last)[:200]}). "
        "Try a different model with REVIEW_OPENROUTER_MODEL.", "structured")


# ---------------------------------------------------------------------------------------------- Anthropic
class AnthropicBackend:
    available = True

    def __init__(self, model: str):
        self.model = model
        self.name = f"anthropic:{model}"

    def structured(self, system: str, user: str, schema: Type[T], *, max_tokens: int, timeout: float):
        from langchain_anthropic import ChatAnthropic  # lazy: offline runs don't need it

        llm = ChatAnthropic(model=self.model, max_tokens=max_tokens, timeout=timeout, max_retries=2)
        sys_msg = {
            "role": "system",
            # rules/docs are identical across the per-file calls of one PR -> cache them
            "content": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        }
        _, parsed, usage = _run_modes(llm, [sys_msg, {"role": "user", "content": user}], schema, ("json_schema", "function_calling"))
        return parsed, usage


# ---------------------------------------------------------------------------------------------- OpenRouter
def explain_openrouter_error(e: Exception, model: str) -> BackendError:
    """Turn a raw API error into a message that says what to do. Keys are scrubbed from anything echoed back."""
    status, text = _status(e), redact_secrets(str(e))
    low, n = text.lower(), type(e).__name__.lower()
    if status == 401:
        return BackendError("OpenRouter rejected the API key (HTTP 401). Check OPENROUTER_API_KEY in .env; keys are created at "
                            "https://openrouter.ai/settings/keys", "auth")
    if status == 402:
        return BackendError(f"Insufficient OpenRouter credits for {model!r} (HTTP 402). Add credits at https://openrouter.ai/settings/credits "
                            "or pick a free model (id ending in :free) with REVIEW_OPENROUTER_MODEL.", "credits")
    if status == 403:
        return BackendError(f"OpenRouter refused the request for {model!r} (HTTP 403): the key, account or privacy settings do not "
                            "allow this model.", "forbidden")
    if status in (400, 404) and "model" in low and any(w in low for w in ("not a valid", "not found", "no endpoints", "does not exist", "invalid model", "unknown")):
        return BackendError(f"OpenRouter does not recognise or cannot serve the model {model!r} (HTTP {status}). "
                            "Run `uv run pr-review check-backend` to list valid ids, then set REVIEW_OPENROUTER_MODEL.", "model")
    if status == 429:
        return BackendError(f"OpenRouter rate limit reached for {model!r} (HTTP 429). Free models allow only a few requests per "
                            "minute and per day; wait, lower REVIEW_MAX_LLM_CALLS, or add credits.", "rate_limit")
    if "timeout" in n:
        return BackendError(f"OpenRouter timed out for {model!r}. Raise REVIEW_MAX_SECONDS or choose a faster model.", "timeout")
    if status and status >= 500:
        return BackendError(f"OpenRouter or its provider failed for {model!r} (HTTP {status}). Retry later or set "
                            "REVIEW_OPENROUTER_FALLBACK_MODELS.", "server")
    return BackendError(f"OpenRouter call failed for {model!r}: {type(e).__name__}: {text[:300]}", "error")


# kinds where trying the next configured fallback model can help
_FALLBACK_KINDS = {"credits", "model", "rate_limit", "server", "timeout", "forbidden", "structured"}


class OpenRouterBackend:
    """Any OpenRouter model, e.g. `anthropic/claude-sonnet-5.5` or a `:free` model. The key is read from the environment
    per call and never stored on the object or logged. `fallback_models` are tried in order when the primary is
    unavailable (no credits, unknown id, rate limited, provider down), so one model disappearing doesn't stop reviews."""

    available = True

    def __init__(self, model: str, base_url: str = OPENROUTER_BASE_URL, fallback_models: Sequence[str] = ()):
        self.model = model
        self.base_url = base_url
        self.fallback_models = tuple(fallback_models)
        self.name = f"openrouter:{model}"
        self._modes: dict[str, str] = {}  # model id -> output mode that worked

    def _call(self, model: str, system: str, user: str, schema: Type[T], max_tokens: int, timeout: float):
        from langchain_openai import ChatOpenAI  # lazy: offline runs don't need it

        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise BackendError("OPENROUTER_API_KEY is not set (checked the environment and .env).", "auth")
        llm = ChatOpenAI(model=model, api_key=key, base_url=self.base_url, max_tokens=max_tokens, timeout=timeout,
                         max_retries=2, default_headers={"X-Title": "pr-review-agent"})
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        known = self._modes.get(model)
        modes = ([known] if known else []) + [m for m in ALL_MODES if m != known]
        try:
            mode, parsed, usage = _run_modes(llm, messages, schema, modes)
        except BackendError:
            raise
        except Exception as e:
            raise explain_openrouter_error(e, model) from e
        self._modes[model] = mode
        return parsed, usage

    def structured(self, system: str, user: str, schema: Type[T], *, max_tokens: int, timeout: float):
        models = [self.model, *self.fallback_models]
        errors: list[str] = []
        for i, m in enumerate(models):
            try:
                return self._call(m, system, user, schema, max_tokens, timeout)
            except BackendError as e:
                errors.append(str(e))
                if e.kind not in _FALLBACK_KINDS or i == len(models) - 1:
                    raise BackendError(" | then ".join(errors), e.kind) from e
        raise AssertionError("unreachable")  # pragma: no cover
