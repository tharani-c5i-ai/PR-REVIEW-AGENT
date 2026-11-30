"""LLM backends behind one tiny interface so the graph is model-agnostic and testable offline.

  NullBackend        no model: deterministic checks only
  AnthropicBackend   Claude directly (ANTHROPIC_API_KEY)
  OpenRouterBackend  any model through OpenRouter's OpenAI-compatible API (OPENROUTER_API_KEY)
"""
from __future__ import annotations

import os
from typing import Any, Optional, Protocol, Type, TypeVar

from pydantic import BaseModel

from pr_reviewer.budget import Usage

T = TypeVar("T", bound=BaseModel)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class Backend(Protocol):
    name: str
    available: bool

    def structured(self, system: str, user: str, schema: Type[T], *, max_tokens: int, timeout: float) -> tuple[Optional[T], Usage]: ...


class NullBackend:
    """No model: only deterministic checks run. Used for the offline baseline and when no API key is set."""

    name = "none"
    available = False

    def structured(self, system, user, schema, *, max_tokens, timeout):  # pragma: no cover
        raise RuntimeError("NullBackend cannot call a model")


def _is_unretryable(e: Exception) -> bool:
    """Errors where a second attempt with a different output format cannot help: bad/missing key, no credits,
    permission, rate limit, timeout, connection. Retrying those only doubles a failing call."""
    status = getattr(e, "status_code", None)
    if status in (401, 402, 403, 404, 429):
        return True
    n = type(e).__name__.lower()
    return any(s in n for s in ("timeout", "auth", "permission", "ratelimit", "connection"))


def _invoke_structured(llm: Any, messages: list, schema: Type[T]) -> tuple[Optional[T], Usage]:
    """Native json_schema output first; fall back to tool calling only when the model rejects the schema mode."""
    try:
        out = llm.with_structured_output(schema, include_raw=True, method="json_schema").invoke(messages)
    except Exception as e:
        if _is_unretryable(e):
            raise
        out = llm.with_structured_output(schema, include_raw=True, method="function_calling").invoke(messages)
    raw = out.get("raw")
    um = getattr(raw, "usage_metadata", None) or {}
    usage = Usage(int(um.get("input_tokens", 0)), int(um.get("output_tokens", 0)))
    return out.get("parsed"), usage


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
        return _invoke_structured(llm, [sys_msg, {"role": "user", "content": user}], schema)


class OpenRouterBackend:
    """Any OpenRouter model, e.g. `anthropic/claude-sonnet-5.5`. The key is read from the environment per call and is
    never stored on the object or logged."""

    available = True

    def __init__(self, model: str, base_url: str = OPENROUTER_BASE_URL):
        self.model = model
        self.base_url = base_url
        self.name = f"openrouter:{model}"

    def structured(self, system: str, user: str, schema: Type[T], *, max_tokens: int, timeout: float):
        from langchain_openai import ChatOpenAI  # lazy: offline runs don't need it

        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set")
        llm = ChatOpenAI(
            model=self.model, api_key=key, base_url=self.base_url, max_tokens=max_tokens, timeout=timeout,
            max_retries=2, default_headers={"X-Title": "pr-review-agent"},
        )
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return _invoke_structured(llm, messages, schema)
