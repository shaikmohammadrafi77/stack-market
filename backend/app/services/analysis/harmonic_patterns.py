"""Harmonic XABCD pattern detection from confirmed swing pivots.

All eleven catalogued names are supported by one ratio engine. Patterns are
geometric hypotheses, not predictions: each record carries the measured ratios,
the allowed ranges, a PRZ, confirmation and invalidation levels, and an explicit
FORMING / CONFIRMED / FAILED / INVALIDATED status.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import volume_sma
from app.services.analysis.structure import find_swings
from app.services.analysis.timeframes import validate_ohlcv

HARMONIC_SPECS: dict[str, dict[str, tuple[float, float]]] = {
    "Gartley": {"ab_xa": (0.55, 0.68), "bc_ab": (0.35, 0.90), "cd_bc": (1.10, 1.65), "ad_xa": (0.72, 0.85)},
    "Bat": {"ab_xa": (0.35, 0.52), "bc_ab": (0.35, 0.90), "cd_bc": (1.55, 2.65), "ad_xa": (0.83, 0.94)},
    "Butterfly": {"ab_xa": (0.72, 0.85), "bc_ab": (0.35, 0.90), "cd_bc": (1.55, 2.30), "ad_xa": (1.20, 1.68)},
    "Crab": {"ab_xa": (0.35, 0.65), "bc_ab": (0.35, 0.90), "cd_bc": (2.20, 3.65), "ad_xa": (1.55, 1.70)},
    "Deep Crab": {"ab_xa": (0.82, 0.95), "bc_ab": (0.35, 0.90), "cd_bc": (2.00, 3.65), "ad_xa": (1.55, 1.70)},
    "Shark": {"ab_xa": (0.35, 0.65), "bc_ab": (1.05, 1.70), "cd_bc": (1.55, 2.30), "ad_xa": (0.85, 1.15)},
    "Cypher": {"ab_xa": (0.35, 0.65), "bc_ab": (1.05, 1.45), "cd_bc": (1.20, 2.05), "ad_xa": (0.75, 0.82)},
    "Alternate Bat": {"ab_xa": (0.33, 0.42), "bc_ab": (0.35, 0.90), "cd_bc": (1.95, 3.65), "ad_xa": (1.08, 1.18)},
    "Five-Zero": {"ab_xa": (0.45, 0.55), "bc_ab": (0.45, 0.55), "cd_bc": (0.45, 0.55), "ad_xa": (0.45, 0.55)},
    "Three Drives": {"ab_xa": (0.55, 0.70), "bc_ab": (1.20, 1.40), "cd_bc": (1.20, 1.40), "ad_xa": (1.55, 1.75)},
    "ABCD": {"bc_ab": (0.55, 0.80), "cd_bc": (1.20, 1.70)},
}

BULLISH = "bullish"
BEARISH = "bearish"


def supported_harmonic_patterns() -> list[str]:
    return sorted(HARMONIC_SPECS)


def _alternating_pivots(df: pd.DataFrame) -> list[dict[str, Any]]:
    swings = find_swings(df, left=2, right=2)
    points = [
        {"index": item["index"], "timestamp": item["timestamp"], "price": item["price"], "kind": "high"}
        for item in swings["highs"]
    ] + [
        {"index": item["index"], "timestamp": item["timestamp"], "price": item["price"], "kind": "low"}
        for item in swings["lows"]
    ]
    points.sort(key=lambda item: item["index"])
    collapsed: list[dict[str, Any]] = []
    for point in points:
        if collapsed and collapsed[-1]["kind"] == point["kind"]:
            if (point["kind"] == "high" and point["price"] >= collapsed[-1]["price"]) or (
                point["kind"] == "low" and point["price"] <= collapsed[-1]["price"]
            ):
                collapsed[-1] = point
            continue
        collapsed.append(point)
    return collapsed


def _status(
    df: pd.DataFrame, *, direction: str, confirmation: float, invalidation: float, formed_at: int
) -> str:
    after = df.iloc[formed_at:]
    if after.empty:
        return "FORMING"
    close = after["close"].astype(float)
    if direction == BULLISH:
        confirm_seen = bool((close > confirmation).any())
        invalid_seen = bool((close < invalidation).any())
        last_beyond = float(close.iloc[-1]) > confirmation
    else:
        confirm_seen = bool((close < confirmation).any())
        invalid_seen = bool((close > invalidation).any())
        last_beyond = float(close.iloc[-1]) < confirmation
    if confirm_seen and last_beyond:
        return "CONFIRMED"
    if confirm_seen and not last_beyond:
        return "FAILED"
    if invalid_seen:
        return "INVALIDATED"
    return "FORMING"


def _ratio_error(ratios: dict[str, float], spec: dict[str, tuple[float, float]]) -> float:
    error = 0.0
    for key, (low, high) in spec.items():
        value = ratios.get(key)
        if value is None:
            return float("inf")
        midpoint = (low + high) / 2.0
        if not low <= value <= high:
            outside = low - value if value < low else value - high
            error += 2.0 + outside / max(midpoint, 1e-9)
        else:
            error += abs(value - midpoint) / max(midpoint, 1e-9)
    return error


def detect_harmonics(
    df: pd.DataFrame,
    *,
    timeframe: str = "1D",
    history_lookup: Any | None = None,
    max_windows: int = 3,
) -> list[dict[str, Any]]:
    """Return the best harmonic match for recent confirmed pivot windows."""
    if df is None or len(df) < 20:
        return []
    frame = validate_ohlcv(df).reset_index(drop=True)
    pivots = _alternating_pivots(frame)
    if len(pivots) < 4:
        return []

    average_volume = volume_sma(frame["volume"], 20)
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()

    for points_required in (5, 4):
        if len(pivots) < points_required:
            continue
        for end in range(len(pivots), points_required - 1, -1):
            window = pivots[end - points_required : end]
            if len(window) < points_required:
                continue
            if window[-1]["index"] in {item[1] for item in seen}:
                continue
            labels = ["X", "A", "B", "C", "D"] if points_required == 5 else ["A", "B", "C", "D"]
            values = {label: point for label, point in zip(labels, window)}
            prices = {label: float(point["price"]) for label, point in values.items()}

            if points_required == 5:
                xa = abs(prices["A"] - prices["X"])
                ab = abs(prices["B"] - prices["A"])
                bc = abs(prices["C"] - prices["B"])
                cd = abs(prices["D"] - prices["C"])
                ad = abs(prices["D"] - prices["A"])
            else:
                xa = abs(prices["B"] - prices["A"])
                ab = abs(prices["C"] - prices["B"])
                bc = abs(prices["D"] - prices["C"])
                cd = bc
                ad = abs(prices["D"] - prices["A"])
            if min(ab, bc, xa) <= 0:
                continue
            ratios = {
                "ab_xa": ab / xa if xa else None,
                "bc_ab": bc / ab if ab else None,
                "cd_bc": cd / bc if bc else None,
                "ad_xa": ad / xa if xa else None,
            }
            ratios = {key: value for key, value in ratios.items() if value is not None}

            best_name = None
            best_error = float("inf")
            best_spec: dict[str, tuple[float, float]] = {}
            for name, spec in HARMONIC_SPECS.items():
                if points_required == 4 and name != "ABCD":
                    continue
                if points_required == 5 and name == "ABCD":
                    continue
                error = _ratio_error(ratios, spec)
                if error < best_error:
                    best_error = error
                    best_name = name
                    best_spec = spec
            if best_name is None or best_error > 1.5:
                continue

            key = (best_name, window[-1]["index"])
            if key in seen:
                continue
            seen.add(key)

            d_point = values["D"]
            direction = BULLISH if d_point["kind"] == "low" else BEARISH
            b_price = prices["B"]
            x_price = prices["X"] if "X" in prices else prices["A"]
            confirmation = b_price
            invalidation = x_price
            status = _status(
                frame,
                direction=direction,
                confirmation=confirmation,
                invalidation=invalidation,
                formed_at=int(d_point["index"]),
            )
            prz_half = 0.05 * max(abs(prices["C"] - prices["D"]), frame["close"].iloc[-1] * 0.001)
            volume_ratio = (
                float(frame["volume"].iloc[-1] / average_volume.iloc[-1])
                if average_volume.notna().any() and float(average_volume.iloc[-1]) > 0
                else None
            )
            examples: list[dict[str, Any]] = []
            if history_lookup is not None:
                try:
                    examples = history_lookup(best_name, direction, timeframe)[:5]
                except Exception:  # noqa: BLE001 - history is optional evidence
                    examples = []
            results.append(
                {
                    "name": best_name,
                    "direction": direction,
                    "timeframe": timeframe,
                    "formation_start": values[labels[0]]["timestamp"],
                    "formation_end": d_point["timestamp"],
                    "points": [
                        {
                            "label": label,
                            "timestamp": values[label]["timestamp"],
                            "price": round(prices[label], 4),
                            "kind": values[label]["kind"],
                        }
                        for label in labels
                    ],
                    "ratios": {key: round(value, 4) for key, value in ratios.items()},
                    "ratio_ranges": {
                        key: list(value) for key, value in best_spec.items()
                    },
                    "ratio_error": round(best_error, 4),
                    "prz": [
                        round(float(d_point["price"]) - prz_half, 2),
                        round(float(d_point["price"]) + prz_half, 2),
                    ],
                    "confirmation_level": round(float(confirmation), 2),
                    "invalidation_level": round(float(invalidation), 2),
                    "volume_confirmed": bool(volume_ratio is not None and volume_ratio >= 1.5),
                    "volume_ratio": None if volume_ratio is None else round(volume_ratio, 4),
                    "historical_examples": examples,
                    "status": status,
                    "explanation": {
                        "formation": f"{best_name} XABCD ratios matched within tolerance.",
                        "confirmation": f"A close beyond {round(float(confirmation), 2)} confirms the reversal.",
                        "invalidation": f"A close beyond {round(float(invalidation), 2)} invalidates the geometry.",
                    },
                    "note": "Harmonic geometry is a hypothesis, not a prediction or probability.",
                }
            )
            if len(results) >= max_windows:
                return results
    return results
