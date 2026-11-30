"""Runtime settings, including the per-review cost and time ceilings. All overridable via REVIEW_* env vars."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_IGNORE = (
    "*.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "*.min.js", "*.min.css", "*.map", "*.snap", "*.svg", "*.png", "*.jpg", "*.jpeg", "*.gif",
    "*.pdf", "*.ico", "dist/*", "build/*", "vendor/*", "node_modules/*", "*_pb2.py",
)


def _num(cast, name: str, default):
    raw = os.environ.get(name, default)
    try:
        return cast(raw)
    except (TypeError, ValueError):
        raise SystemExit(f"{name} must be a number but is {raw!r} - fix it in .env or the environment") from None


def _f(name: str, default: float) -> float:
    return _num(float, name, default)


def _i(name: str, default: int) -> int:
    return _num(int, name, default)


@dataclass
class Settings:
    model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    # model id used with --backend openrouter (OpenRouter's naming: provider/model)
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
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
        d.model = os.environ.get("REVIEW_MODEL", d.model)
        d.openrouter_model = os.environ.get("REVIEW_OPENROUTER_MODEL", d.openrouter_model)
        d.price_in_per_mtok = _f("REVIEW_PRICE_IN_PER_MTOK", d.price_in_per_mtok)
        d.price_out_per_mtok = _f("REVIEW_PRICE_OUT_PER_MTOK", d.price_out_per_mtok)
        d.max_cost_usd = _f("REVIEW_MAX_COST_USD", d.max_cost_usd)
        d.max_seconds = _f("REVIEW_MAX_SECONDS", d.max_seconds)
        d.max_llm_calls = _i("REVIEW_MAX_LLM_CALLS", d.max_llm_calls)
        d.max_findings = _i("REVIEW_MAX_FINDINGS", d.max_findings)
        d.min_confidence = _f("REVIEW_MIN_CONFIDENCE", d.min_confidence)
        d.max_files = _i("REVIEW_MAX_FILES", d.max_files)
        d.use_critic = os.environ.get("REVIEW_CRITIC", "1") not in ("0", "false", "False")
        return d
