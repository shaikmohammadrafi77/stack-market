"""AI agent plan: a labelled WATCH plan when no confirmed signal exists.

This bridges "identification" and "signal" without forcing a trade. It always
carries ``not_a_signal = True`` unless the decision engine itself produced
BUY/SELL. Every level is computed from real candles; nothing is invented.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis.indicators import atr
from app.services.analysis.position_sizing import ContractSpec, size_position
from app.services.analysis.structure import support_resistance, structure_state
from app.services.analysis.timeframes import validate_ohlcv

LONG = "long"
SHORT = "short"

PRINCIPLES = (
    {
        "trader": "Richard Dennis",
        "principle": "Trend following: act on breakouts in the direction of the larger trend.",
        "applied_to": "Trigger uses the 20/55-bar structure and the higher-timeframe trend filter.",
    },
    {
        "trader": "Jesse Livermore",
        "principle": "Trade with the main trend, buy strength, cut losses and let winners run.",
        "applied_to": "Entry is a breakout/retest, never averaging down; stop is fixed before entry.",
    },
    {
        "trader": "Paul Tudor Jones",
        "principle": "Risk control first: define the loss before the reward.",
        "applied_to": "Hard stop and position size are computed before targets are shown.",
    },
    {
        "trader": "Jim Simons",
        "principle": "Rules must be measurable and tested, not narrative.",
        "applied_to": "Every field is deterministic; no accuracy or probability is claimed.",
    },
    {
        "trader": "George Soros / Ray Dalio",
        "principle": "Regime and reflexivity context; balance risk across exposures.",
        "applied_to": "Regime is displayed, and macro status is UNAVAILABLE when data is missing.",
    },
    {
        "trader": "Warren Buffett / Benjamin Graham",
        "principle": "Margin of safety and a long horizon.",
        "applied_to": "Long-term context only; it is not used as an intraday entry trigger.",
    },
)


def _r(value: Any, digits: int = 2) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, digits) if math.isfinite(number) else None


def _direction(
    decision: dict[str, Any], higher_timeframe_regime: str | None, intraday: dict[str, Any]
) -> tuple[str | None, str]:
    if decision.get("direction") in {LONG, SHORT}:
        return decision["direction"], "decision_engine"
    regime = (higher_timeframe_regime or "").lower()
    if "bullish" in regime:
        return LONG, "higher_timeframe_regime"
    if "bearish" in regime:
        return SHORT, "higher_timeframe_regime"
    structure = (
        ((intraday.get("timeframes") or {}).get("5M") or {}).get("structure") or {}
    )
    if structure.get("trend") == "up":
        return LONG, "5m_structure"
    if structure.get("trend") == "down":
        return SHORT, "5m_structure"
    return None, "none"


def build_agent_plan(
    *,
    ticker: str,
    timeframe: str,
    frame_5m: pd.DataFrame | None,
    decision: dict[str, Any],
    higher_timeframe_regime: str | None,
    intraday: dict[str, Any],
    equity: float = 100_000.0,
    risk_pct: float = 1.0,
    market_open: bool = False,
    instrument_type: str = "stock",
) -> dict[str, Any]:
    """Return a WATCH plan (or CONFIRMED when the decision is BUY/SELL)."""
    direction, basis = _direction(decision, higher_timeframe_regime, intraday)
    strategy = (decision.get("setup") or {}).get("setup_type")

    base: dict[str, Any] = {
        "ticker": ticker,
        "timeframe": timeframe,
        "status": "WATCH" if direction else "NO_TRADE",
        "label": "AI AGENT PLAN (WATCH - NOT CONFIRMED)",
        "direction": direction,
        "bias_source": basis,
        "strategy": strategy,
        "not_a_signal": True,
        "entry": None,
        "entry_zone": None,
        "trigger_level": None,
        "stop_loss": None,
        "target_1": None,
        "target_2": None,
        "risk_reward_t1": None,
        "risk_reward_t2": None,
        "position_sizing": None,
        "missing_conditions": [],
        "confirmation_conditions": [],
        "invalidation": None,
        "principles": list(PRINCIPLES),
        "note": (
            "A conditional plan, not a BUY/SELL signal. The decision engine has not "
            "confirmed a trade. Levels are invalid without the stated trigger."
        ),
    }

    # A real decision with levels is authoritative; never recompute over it.
    levels = decision.get("levels") or {}
    if levels.get("entry") and direction:
        confirmed = decision.get("decision") in {"BUY", "SELL"}
        base.update(
            {
                "status": "CONFIRMED" if confirmed else "WATCH",
                "label": "AI AGENT PLAN" if confirmed else "AI AGENT PLAN (WATCH - NOT CONFIRMED)",
                "entry": levels.get("entry"),
                "entry_zone": levels.get("entry_zone"),
                "trigger_level": levels.get("entry"),
                "stop_loss": levels.get("stop_loss"),
                "target_1": levels.get("target_1"),
                "target_2": levels.get("target_2"),
                "risk_reward_t1": levels.get("risk_reward"),
                "risk_reward_t2": (
                    _r(
                        abs(float(levels["target_2"]) - float(levels["entry"]))
                        / abs(float(levels["entry"]) - float(levels["stop_loss"])),
                        2,
                    )
                    if levels.get("target_2") and levels.get("stop_loss") != levels.get("entry")
                    else None
                ),
                "invalidation": decision.get("invalidation"),
                "not_a_signal": not confirmed,
            }
        )
        base["position_sizing"] = size_position(
            equity=equity,
            risk_pct=risk_pct,
            entry=float(levels["entry"]),
            stop=float(levels["stop_loss"]),
            direction=direction,
            spec=ContractSpec(),
            available_capital=equity,
        )
        base["missing_conditions"] = [
            f"{gate.get('gate')}: {gate.get('detail')}"
            for gate in (decision.get("gates") or [])
            if gate.get("status") in {"failed", "waived"}
        ][:8]
        return base

    if frame_5m is None or len(frame_5m) < 30 or not direction:
        base["missing_conditions"] = [
            "No directional context or not enough 5m candles for a watch plan."
        ]
        return base

    frame = validate_ohlcv(frame_5m).reset_index(drop=True)
    price = float(frame["close"].iloc[-1])
    atr_series = atr(frame, 14).dropna()
    atr_value = float(atr_series.iloc[-1]) if len(atr_series) else price * 0.005
    if atr_value <= 0:
        base["missing_conditions"] = ["ATR is unavailable; no stop can be computed."]
        return base
    levels = support_resistance(frame)
    recent_low = float(frame["low"].iloc[-10:].min())
    recent_high = float(frame["high"].iloc[-10:].max())

    if direction == LONG:
        candidates = [float(v) for v in levels["resistances"] if float(v) > price]
        trigger = min(candidates) if candidates else max(recent_high, price + 0.5 * atr_value)
        entry = trigger
        zone = [trigger, trigger + 0.2 * atr_value]
        stop = min(recent_low, entry - 1.5 * atr_value)
    else:
        candidates = [float(v) for v in levels["supports"] if float(v) < price]
        trigger = max(candidates) if candidates else min(recent_low, price - 0.5 * atr_value)
        entry = trigger
        zone = [trigger - 0.2 * atr_value, trigger]
        stop = max(recent_high, entry + 1.5 * atr_value)

    risk = abs(entry - stop)
    if risk <= 0:
        base["missing_conditions"] = ["Stop equals trigger; risk per unit is zero."]
        return base
    target_1 = entry + 1.5 * risk if direction == LONG else entry - 1.5 * risk
    target_2 = entry + 2.5 * risk if direction == LONG else entry - 2.5 * risk

    missing: list[str] = []
    for gate in decision.get("gates") or []:
        if gate.get("status") in {"failed", "waived"}:
            missing.append(f"{gate.get('gate')}: {gate.get('detail')}")
    for reason in decision.get("reasons_against") or []:
        if reason not in missing:
            missing.append(reason)
    if not market_open:
        missing.append("Market is closed; the plan cannot be executed until the next session.")
    if instrument_type == "index":
        missing.append(
            "Index is not directly tradable; futures/options need actual contract specifications."
        )
    if not missing:
        missing.append("No confirmed 5m setup with acceptable reward-to-risk.")

    base.update(
        {
            "entry": _r(entry),
            "entry_zone": [_r(zone[0]), _r(zone[1])],
            "trigger_level": _r(trigger),
            "stop_loss": _r(stop),
            "target_1": _r(target_1),
            "target_2": _r(target_2),
            "risk_reward_t1": 1.5,
            "risk_reward_t2": 2.5,
            "current_price": _r(price),
            "distance_to_trigger_pct": _r((trigger - price) / price * 100, 2) if price else None,
            "position_sizing": size_position(
                equity=equity,
                risk_pct=risk_pct,
                entry=entry,
                stop=stop,
                direction=direction,
                spec=ContractSpec(),
                available_capital=equity,
            ),
            "missing_conditions": missing[:8],
            "confirmation_conditions": (
                [
                    f"5m close above {_r(trigger)} with volume > 1.5x the 20-bar average.",
                    "Higher timeframe remains bullish.",
                    "1m EMA/MACD confirms and the retest holds.",
                ]
                if direction == LONG
                else [
                    f"5m close below {_r(trigger)} with volume > 1.5x the 20-bar average.",
                    "Higher timeframe turns down or at least not strongly bullish.",
                    "1m EMA/MACD confirms and the retest fails.",
                ]
            ),
            "invalidation": (
                f"A close below {_r(stop)} invalidates the long watch plan."
                if direction == LONG
                else f"A close above {_r(stop)} invalidates the short watch plan."
            ),
            "structure": structure_state(frame).get("trend"),
        }
    )
    return base
