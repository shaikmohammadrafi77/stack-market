"""Deterministic tick-quality and latency accounting for market-data streams.

This module never creates prices. It classifies ticks that were genuinely
received, drops duplicates and out-of-order updates from the live price,
flags suspected gaps, and records latency samples for honest reporting.

Stages are recorded separately:
  exchange_to_backend  exchange trade time -> backend receipt
  backend_processing   backend receipt -> processing complete
  signal_generation    processing complete -> signal emitted
  backend_to_client    backend send -> browser receipt (frontend)
  client_render        browser receipt -> paint (frontend)
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

ACCEPTED = "accepted"
ACCEPTED_GAP = "accepted_gap"
DUPLICATE = "duplicate"
OUT_OF_ORDER = "out_of_order"
INVALID = "invalid"
MISSING_TIMESTAMP = "missing_timestamp"

LATENCY_STAGES: tuple[str, ...] = (
    "exchange_to_backend",
    "backend_processing",
    "signal_generation",
    "backend_to_client",
    "client_render",
)


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat()


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value: Any) -> int | None:
    number = _finite(value)
    return int(number) if number is not None else None


@dataclass
class _InstrumentState:
    last_trade_ms: int | None = None
    last_price: float | None = None
    last_quantity: int | None = None
    last_accepted_at_ms: int | None = None
    accepted: int = 0
    duplicates: int = 0
    out_of_order: int = 0
    gaps: int = 0
    invalid: int = 0
    missing_timestamp: int = 0


class TickQualityMonitor:
    """Thread-safe per-instrument tick classifier.

    A tick is only allowed to replace the live price when it is authentic,
    numerically valid, and not older than the last accepted tick. Rejected
    ticks are counted with a reason, never silently dropped or rewritten.
    """

    def __init__(
        self,
        *,
        max_gap_ms: int = 5000,
        clock: Callable[[], int] | None = None,
    ) -> None:
        if max_gap_ms <= 0:
            raise ValueError("max_gap_ms must be positive")
        self.max_gap_ms = int(max_gap_ms)
        self._clock = clock or (lambda: int(time.time() * 1000))
        self._state: dict[str, _InstrumentState] = {}
        self._guard = threading.Lock()

    def observe(self, tick: dict[str, Any], *, now_ms: int | None = None) -> dict[str, Any]:
        """Classify one received tick and update per-instrument state."""
        ticker = str(tick.get("ticker") or "").strip()
        price = _finite(tick.get("last_price"))
        trade_ms = _int_or_none(tick.get("last_traded_time_ms"))
        quantity = _int_or_none(tick.get("last_traded_quantity"))
        seen_ms = now_ms if now_ms is not None else self._clock()

        if not ticker:
            return {
                "ticker": ticker,
                "status": INVALID,
                "accepted": False,
                "reason": "ticker is missing",
            }

        with self._guard:
            state = self._state.setdefault(ticker, _InstrumentState())

            if price is None or price <= 0:
                state.invalid += 1
                return {
                    "ticker": ticker,
                    "status": INVALID,
                    "accepted": False,
                    "reason": "last_price is missing, non-finite or non-positive",
                }

            if trade_ms is None or trade_ms <= 0:
                state.missing_timestamp += 1
                return {
                    "ticker": ticker,
                    "status": MISSING_TIMESTAMP,
                    "accepted": True,
                    "reason": "exchange timestamp is missing; tick cannot be ordered or deduplicated",
                }

            gap_ms: int | None = None
            if state.last_trade_ms is not None:
                if (
                    trade_ms == state.last_trade_ms
                    and price == state.last_price
                    and quantity == state.last_quantity
                ):
                    state.duplicates += 1
                    return {
                        "ticker": ticker,
                        "status": DUPLICATE,
                        "accepted": False,
                        "reason": "identical timestamp, price and quantity",
                    }
                if trade_ms < state.last_trade_ms:
                    state.out_of_order += 1
                    return {
                        "ticker": ticker,
                        "status": OUT_OF_ORDER,
                        "accepted": False,
                        "reason": "exchange timestamp is older than the last accepted tick",
                        "last_trade_ms": state.last_trade_ms,
                    }
                gap_ms = trade_ms - state.last_trade_ms

            state.last_trade_ms = trade_ms
            state.last_price = price
            state.last_quantity = quantity
            state.last_accepted_at_ms = seen_ms
            state.accepted += 1

            if gap_ms is not None and gap_ms > self.max_gap_ms:
                state.gaps += 1
                return {
                    "ticker": ticker,
                    "status": ACCEPTED_GAP,
                    "accepted": True,
                    "gap_ms": gap_ms,
                    "reason": f"no tick for {gap_ms} ms (threshold {self.max_gap_ms} ms)",
                }

            return {
                "ticker": ticker,
                "status": ACCEPTED,
                "accepted": True,
                "gap_ms": gap_ms,
            }

    def summary(self) -> dict[str, Any]:
        with self._guard:
            instruments = {
                ticker: {
                    "last_trade_time": _iso(state.last_trade_ms),
                    "last_price": state.last_price,
                    "last_accepted_at": _iso(state.last_accepted_at_ms),
                    "accepted": state.accepted,
                    "duplicates": state.duplicates,
                    "out_of_order": state.out_of_order,
                    "gaps": state.gaps,
                    "invalid": state.invalid,
                    "missing_timestamp": state.missing_timestamp,
                }
                for ticker, state in self._state.items()
            }
        totals = {
            key: sum(item[key] for item in instruments.values())
            for key in (
                "accepted",
                "duplicates",
                "out_of_order",
                "gaps",
                "invalid",
                "missing_timestamp",
            )
        }
        return {"instruments": instruments, "totals": totals}


def nearest_rank_percentile(sorted_values: list[float], percentile: float) -> float | None:
    """Nearest-rank percentile (no interpolation).

    For n samples the rank is ceil(p/100 * n), clamped to [1, n]. The method is
    stated explicitly so reported p95/p99 values are reproducible.
    """
    if not sorted_values:
        return None
    if not 0 < percentile <= 100:
        raise ValueError("percentile must be in (0, 100]")
    rank = max(1, math.ceil(percentile / 100 * len(sorted_values)))
    return sorted_values[min(rank, len(sorted_values)) - 1]


class LatencyTracker:
    """Bounded, thread-safe latency samples per pipeline stage."""

    def __init__(self, *, max_samples_per_stage: int = 5000) -> None:
        if max_samples_per_stage <= 0:
            raise ValueError("max_samples_per_stage must be positive")
        self.max_samples_per_stage = int(max_samples_per_stage)
        self._samples: dict[str, deque[float]] = {
            stage: deque(maxlen=self.max_samples_per_stage) for stage in LATENCY_STAGES
        }
        self._guard = threading.Lock()

    def record(self, stage: str, value_ms: float) -> None:
        """Record one latency sample.

        Negative values are kept on purpose: for exchange-time based stages a
        negative number means the local clock is ahead/behind the exchange,
        which must be visible rather than hidden by clamping.
        """
        if stage not in self._samples:
            raise ValueError(f"Unknown latency stage '{stage}'.")
        number = _finite(value_ms)
        if number is None:
            raise ValueError("Latency sample must be finite.")
        with self._guard:
            self._samples[stage].append(number)

    def summary(self) -> dict[str, Any]:
        with self._guard:
            raw = {stage: list(values) for stage, values in self._samples.items()}

        summary: dict[str, Any] = {}
        for stage, values in raw.items():
            if not values:
                summary[stage] = {
                    "count": 0,
                    "avg_ms": None,
                    "median_ms": None,
                    "p95_ms": None,
                    "p99_ms": None,
                    "max_ms": None,
                    "min_ms": None,
                    "negative_samples": 0,
                }
                continue
            ordered = sorted(values)
            summary[stage] = {
                "count": len(ordered),
                "avg_ms": round(sum(ordered) / len(ordered), 3),
                "median_ms": round(nearest_rank_percentile(ordered, 50) or 0.0, 3),
                "p95_ms": round(nearest_rank_percentile(ordered, 95) or 0.0, 3),
                "p99_ms": round(nearest_rank_percentile(ordered, 99) or 0.0, 3),
                "max_ms": round(ordered[-1], 3),
                "min_ms": round(ordered[0], 3),
                "negative_samples": sum(1 for value in ordered if value < 0),
            }
        return {
            "method": "nearest-rank percentiles over a bounded ring buffer",
            "max_samples_per_stage": self.max_samples_per_stage,
            "stages": summary,
        }
