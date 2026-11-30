"""Per-review cost / time / call ceilings.

Calls are *reserved* before they start (worst-case estimate) so parallel branches cannot jointly overshoot the
ceiling, then *settled* with actual token usage.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class Budget:
    def __init__(
        self,
        max_cost_usd: float,
        max_seconds: float,
        max_calls: int,
        price_in_per_mtok: float,
        price_out_per_mtok: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.max_cost = max_cost_usd
        self.max_seconds = max_seconds
        self.max_calls = max_calls
        self.p_in = price_in_per_mtok
        self.p_out = price_out_per_mtok
        self._clock = clock
        self._t0 = clock()
        self._lock = threading.Lock()
        self.spent = 0.0
        self.reserved = 0.0
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.stopped_by: Optional[str] = None

    # ---- helpers
    def cost_of(self, u: Usage) -> float:
        return (u.input_tokens * self.p_in + u.output_tokens * self.p_out) / 1_000_000

    def estimate(self, in_chars: int, max_out_tokens: int) -> float:
        return self.cost_of(Usage(int(in_chars / 3.0), max_out_tokens))

    def elapsed(self) -> float:
        return self._clock() - self._t0

    def remaining_seconds(self) -> float:
        return max(1.0, self.max_seconds - self.elapsed())

    def exceeded(self) -> Optional[str]:
        if self.elapsed() >= self.max_seconds:
            return "time_ceiling"
        if self.spent >= self.max_cost:
            return "cost_ceiling"
        if self.calls >= self.max_calls:
            return "call_ceiling"
        return None

    # ---- reserve / settle
    def reserve(self, in_chars: int, max_out_tokens: int) -> tuple[float, Optional[str]]:
        est = self.estimate(in_chars, max_out_tokens)
        with self._lock:
            reason = self.exceeded()
            if reason is None and self.spent + self.reserved + est > self.max_cost:
                reason = "cost_ceiling"
            if reason:
                self.stopped_by = self.stopped_by or reason
                return 0.0, reason
            self.reserved += est
            self.calls += 1
            return est, None

    def settle(self, reserved: float, usage: Optional[Usage]) -> None:
        with self._lock:
            self.reserved = max(0.0, self.reserved - reserved)
            if usage:
                self.spent += self.cost_of(usage)
                self.input_tokens += usage.input_tokens
                self.output_tokens += usage.output_tokens

    def snapshot(self) -> dict:
        return {
            "cost_usd": round(self.spent, 6),
            "seconds": round(self.elapsed(), 3),
            "llm_calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "max_cost_usd": self.max_cost,
            "max_seconds": self.max_seconds,
            "stopped_by": self.stopped_by,
            "within_ceiling": self.spent <= self.max_cost and self.elapsed() <= self.max_seconds,
        }
