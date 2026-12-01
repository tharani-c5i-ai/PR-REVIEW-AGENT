"""Runtime settings, including the per-review cost and time ceilings. All overridable via environment variables
(or .env). Every invalid value stops the program with a message naming the exact variable, the expected format and an
example. Missing optional variables fall back to the defaults below. API keys are NOT part of Settings: they are read
from the environment only where used, and never printed."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Optional

DEFAULT_IGNORE = (
    "*.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "*.min.js", "*.min.css", "*.map", "*.snap", "*.svg", "*.png", "*.jpg", "*.jpeg", "*.gif",
    "*.pdf", "*.ico", "dist/*", "build/*", "vendor/*", "node_modules/*", "*_pb2.py",
)

BACKENDS = ("auto", "anthropic", "openrouter", "none")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def _fail(name: str, expected: str, example: str, raw) -> "SystemExit":
    return SystemExit(f"{name} must be {expected} (for example {example}) but is {raw!r}. Fix it in .env or the environment.")


def _num(cast: Callable, name: str, default, *, minimum: Optional[float] = None, maximum: Optional[float] = None,
         expected: str = "a number", example: str = "180"):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = cast(raw.strip())
    except (TypeError, ValueError):
        raise _fail(name, expected, example, raw) from None
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        lo = "-inf" if minimum is None else minimum
        hi = "+inf" if maximum is None else maximum
        raise _fail(name, f"{expected} between {lo} and {hi}", example, raw)
    return value


def _f(name: str, default: float, minimum: Optional[float] = 0.0, maximum: Optional[float] = None, example: str = "180") -> float:
    return _num(float, name, default, minimum=minimum, maximum=maximum, expected="a number", example=example)


def _i(name: str, default: int, minimum: Optional[int] = 1, maximum: Optional[int] = None, example: str = "20") -> int:
    return _num(int, name, default, minimum=minimum, maximum=maximum, expected="a whole number", example=example)


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    v = raw.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise _fail(name, "true or false", "true", raw)


@dataclass
class Settings:
    # Model id for --backend anthropic (Anthropic naming, e.g. claude-sonnet-5-5). Set REVIEW_MODEL for that backend.
    model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    # Model id for --backend openrouter (OpenRouter naming: provider/model, e.g. anthropic/claude-sonnet-5.5 or a :free id)
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    openrouter_base_url: str = OPENROUTER_BASE_URL
    # tried in order when the primary OpenRouter model is unavailable (no credits, unknown id, rate limited, provider down)
    openrouter_fallback_models: tuple = ()
    backend: str = "auto"  # auto | anthropic | openrouter | none
    # USD per million tokens; used only for budget accounting. Override to match your model's price list.
    price_in_per_mtok: float = 0.0
    price_out_per_mtok: float = 0.0
    # --- ceilings (per review) ---
    max_cost_usd: float = 0.50
    max_seconds: float = 180.0
    max_llm_calls: int = 20
    # --- sizing ---
    max_output_tokens: int = 4096
    max_findings: int = 15
    min_confidence: float = 0.6
    context_lines: int = 25
    max_unit_chars: int = 24000
    max_context_chars: int = 12000
    max_rules_chars: int = 14000
    max_files: int = 25
    use_critic: bool = True
    dry_run: bool = False
    ignore_globs: tuple = field(default_factory=lambda: DEFAULT_IGNORE)

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        d.model = os.environ.get("REVIEW_MODEL", "").strip() or d.model
        d.openrouter_model = os.environ.get("REVIEW_OPENROUTER_MODEL", "").strip() or d.openrouter_model
        d.openrouter_base_url = (os.environ.get("OPENROUTER_BASE_URL", "").strip() or d.openrouter_base_url).rstrip("/")
        if not d.openrouter_base_url.startswith(("http://", "https://")):
            raise _fail("OPENROUTER_BASE_URL", "a URL starting with http:// or https://", OPENROUTER_BASE_URL, d.openrouter_base_url)
        fb = os.environ.get("REVIEW_OPENROUTER_FALLBACK_MODELS", "")
        d.openrouter_fallback_models = tuple(m.strip() for m in fb.split(",") if m.strip())
        d.backend = os.environ.get("REVIEW_BACKEND", "").strip().lower() or d.backend
        if d.backend not in BACKENDS:
            raise _fail("REVIEW_BACKEND", "one of " + ", ".join(BACKENDS), "openrouter", d.backend)
        d.price_in_per_mtok = _f("REVIEW_PRICE_IN_PER_MTOK", d.price_in_per_mtok, example="2.0")
        d.price_out_per_mtok = _f("REVIEW_PRICE_OUT_PER_MTOK", d.price_out_per_mtok, example="10.0")
        d.max_cost_usd = _f("REVIEW_MAX_COST_USD", d.max_cost_usd, example="0.50")
        d.max_seconds = _f("REVIEW_MAX_SECONDS", d.max_seconds, minimum=1.0, example="180")
        d.max_llm_calls = _i("REVIEW_MAX_LLM_CALLS", d.max_llm_calls, example="20")
        d.max_findings = _i("REVIEW_MAX_FINDINGS", d.max_findings, example="15")
        d.min_confidence = _f("REVIEW_MIN_CONFIDENCE", d.min_confidence, minimum=0.0, maximum=1.0, example="0.6")
        d.max_files = _i("REVIEW_MAX_FILES", d.max_files, example="25")
        d.use_critic = _bool("REVIEW_CRITIC", d.use_critic)
        return d
