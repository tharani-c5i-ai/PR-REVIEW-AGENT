"""Read-only OpenRouter helpers: key status and model catalog. These never run a model, so they cost nothing.
Used by `pr-review check-backend` to verify a configuration BEFORE spending anything on a review."""
from __future__ import annotations

import difflib
from typing import Optional

import httpx


def list_models(base_url: str, client: Optional[httpx.Client] = None) -> list[dict]:
    r = (client or httpx).get(f"{base_url}/models", timeout=30)
    r.raise_for_status()
    return r.json().get("data", [])


def key_info(base_url: str, key: str, client: Optional[httpx.Client] = None) -> tuple[int, dict]:
    """(status_code, data). 200 = valid key. The key is only sent as the Authorization header and never returned."""
    r = (client or httpx).get(f"{base_url}/key", headers={"Authorization": f"Bearer {key}"}, timeout=30)
    try:
        data = r.json().get("data", {}) if r.status_code == 200 else {}
    except ValueError:
        data = {}
    return r.status_code, data


def find_model(models: list[dict], model_id: str) -> Optional[dict]:
    return next((m for m in models if m.get("id") == model_id), None)


def suggest(models: list[dict], model_id: str, n: int = 5) -> list[str]:
    ids = [m["id"] for m in models if "id" in m]
    close = difflib.get_close_matches(model_id, ids, n=n, cutoff=0.5)
    if close:
        return close
    provider = model_id.split("/")[0]
    return [i for i in ids if i.startswith(provider + "/")][:n]


def price_per_mtok(model: dict) -> tuple[float, float]:
    p = model.get("pricing") or {}
    return float(p.get("prompt") or 0) * 1e6, float(p.get("completion") or 0) * 1e6


def capabilities(model: dict) -> dict:
    sp = model.get("supported_parameters") or []
    return {"structured": "structured_outputs" in sp or "response_format" in sp, "tools": "tools" in sp,
            "context": model.get("context_length")}
