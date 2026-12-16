"""Central decision engine: BUY / SELL / WAIT / NO TRADE with explicit gates.

The engine is deliberately conservative:

* missing, stale or invalid data -> NO TRADE
* a 5m setup is required before any actionable decision
* higher timeframes can veto a setup
* the 1m timeframe can only confirm or delay, never flip the bias

``confidence`` is always ``None`` with ``confidence_status = "uncalibrated"``
until a real out-of-sample calibration artifact exists. ``confluence_score`` is
a transparent weighted checklist, not a probability.
"""

from __future__ import annotations

from typing import Any

from app.services.analysis.trend import regime_bias

BUY = "BUY"
SELL = "SELL"
WAIT = "WAIT"
NO_TRADE = "NO TRADE"

PASSED = "passed"
FAILED = "failed"
WAIVED = "waived"

STRONG_BULL = "strong_bullish"
STRONG_BEAR = "strong_bearish"

WEIGHTS: dict[str, int] = {
    "trend": 25,
    "hourly": 20,
    "dependency": 20,
    "setup": 20,
    "execution": 15,
}


def _gate(name: str, status: str, detail: str, *, score: float | None = None) -> dict[str, Any]:
    return {"gate": name, "status": status, "detail": detail, "score": score}


def _trend_view(long_term: dict[str, Any]) -> dict[str, Any]:
    timeframes = long_term.get("timeframes") or {}
    daily = (timeframes.get("1D") or {}).get("regime")
    weekly = (timeframes.get("1W") or {}).get("regime")
    monthly = (timeframes.get("1MO") or {}).get("regime")
    yearly = (timeframes.get("1Y") or {}).get("regime")

    daily_bias = regime_bias(daily)
    weekly_bias = regime_bias(weekly)

    if daily_bias >= 1 and weekly_bias >= 1:
        direction = "bullish"
    elif daily_bias <= -1 and weekly_bias <= -1:
        direction = "bearish"
    elif daily_bias == 0 and weekly_bias == 0:
        direction = "neutral"
    elif daily_bias * weekly_bias < 0:
        direction = "conflict"
    else:
        direction = "bullish" if max(daily_bias, weekly_bias) > 0 else "bearish"

    strong_opposite = False
    if direction == "bullish":
        strong_opposite = STRONG_BEAR in {daily, weekly}
    elif direction == "bearish":
        strong_opposite = STRONG_BULL in {daily, weekly}

    return {
        "direction": direction,
        "daily": daily,
        "weekly": weekly,
        "monthly": monthly,
        "yearly": yearly,
        "daily_bias": daily_bias,
        "weekly_bias": weekly_bias,
        "strong_opposite": bool(strong_opposite),
    }


def _hourly_view(
    hourly: dict[str, Any] | None,
    *,
    direction: str,
) -> dict[str, Any]:
    if not hourly or hourly.get("status") != "ok":
        return {
            "available": False,
            "supporting_patterns": [],
            "opposing_patterns": [],
            "provisional_patterns": [],
            "structure": None,
            "regime": None,
        }

    expected = "bullish" if direction == "long" else "bearish"
    supporting: list[dict[str, Any]] = []
    opposing: list[dict[str, Any]] = []
    provisional: list[dict[str, Any]] = []
    for pattern in hourly.get("patterns") or []:
        status = pattern.get("confirmation_status")
        if status == "provisional":
            if pattern.get("direction") == expected:
                provisional.append(pattern)
            continue
        if status != "confirmed" or not pattern.get("context_ok"):
            continue
        if pattern.get("direction") == expected:
            supporting.append(pattern)
        elif pattern.get("direction") in {"bullish", "bearish"}:
            opposing.append(pattern)

    return {
        "available": True,
        "regime": hourly.get("regime"),
        "structure": hourly.get("structure"),
        "supporting_patterns": supporting,
        "opposing_patterns": opposing,
        "provisional_patterns": provisional,
    }


def decide(
    *,
    ticker: str,
    price: float | None,
    data_quality: dict[str, Any],
    long_term: dict[str, Any] | None,
    hourly: dict[str, Any] | None,
    dependency: dict[str, Any] | None,
    setups: dict[str, Any] | None,
    execution: dict[str, Any] | None,
    min_rr: float = 1.5,
) -> dict[str, Any]:
    """Combine every timeframe into one actionable (or non-actionable) decision."""
    gates: list[dict[str, Any]] = []
    reasons_for: list[str] = []
    reasons_against: list[str] = []

    base: dict[str, Any] = {
        "ticker": ticker,
        "decision": NO_TRADE,
        "direction": None,
        "confidence": None,
        "confidence_status": "uncalibrated",
        "confidence_note": (
            "Confidence percentages require out-of-sample calibration. "
            "None is reported until that artifact exists."
        ),
        "confluence_score": 0,
        "score_components": {},
        "gates": gates,
        "reasons_for": reasons_for,
        "reasons_against": reasons_against,
        "price": None if price is None else round(float(price), 4),
        "levels": None,
        "invalidation": None,
        "expires_at": None,
        "data_quality": data_quality,
        "rule_based": True,
        "disclaimer": "Educational research tool, not financial advice. No accuracy is promised.",
    }

    # --- gate 1: data quality ------------------------------------------------
    if not data_quality.get("ok"):
        issues = "; ".join(data_quality.get("issues") or ["data unavailable"])
        gates.append(_gate("data_quality", FAILED, issues))
        reasons_against.append(f"Data quality gate failed: {issues}")
        return base
    gates.append(_gate("data_quality", PASSED, "All required datasets are present and fresh."))

    # --- gate 2: higher-timeframe trend -------------------------------------
    if not long_term or (long_term.get("overall") or {}).get("status") != "ok":
        gates.append(_gate("higher_timeframe", FAILED, "Daily/weekly trend is unavailable."))
        reasons_against.append("Higher-timeframe trend is unavailable (insufficient history).")
        return base

    trend = _trend_view(long_term)
    overall = long_term.get("overall") or {}
    gates.append(
        _gate(
            "higher_timeframe",
            PASSED,
            f"Overall regime {overall.get('regime')} (score {overall.get('score')}); "
            f"1D={trend['daily']}, 1W={trend['weekly']}.",
            score=float(overall.get("score") or 0.0),
        )
    )

    # --- gate 3: 5m setup ----------------------------------------------------
    best = (setups or {}).get("best")
    if not best:
        reason = (setups or {}).get("reason") or "No valid 5m setup was detected."
        gates.append(_gate("setup", FAILED, reason))
        reasons_against.append(reason)
        base["data_quality"] = data_quality
        return base

    direction = best.get("direction")
    rr = float(best.get("risk_reward") or 0.0)
    if direction not in {"long", "short"} or rr < min_rr:
        gates.append(_gate("setup", FAILED, f"Risk/reward {rr:.2f} is below the {min_rr:.1f} minimum."))
        reasons_against.append(f"Risk/reward {rr:.2f} below minimum {min_rr:.1f}.")
        return base

    setup_score = min(1.0, float(best.get("setup_quality") or 0) / 100.0)
    gates.append(
        _gate(
            "setup",
            PASSED,
            f"{best.get('setup_type')} ({direction}); RR {rr:.2f}; "
            f"entry {best.get('entry')}, stop {best.get('stop_loss')}.",
            score=setup_score,
        )
    )
    reasons_for.append(f"Valid 5m {best.get('setup_type','setup')} with RR {rr:.2f}.")

    # --- gate 4: higher-timeframe permission -------------------------------
    conflicts = 0
    if direction == "long" and trend["direction"] == "bearish":
        conflicts += 1
    if direction == "short" and trend["direction"] == "bullish":
        conflicts += 1
    if direction == "long" and trend["direction"] == "conflict":
        conflicts += 1
    if direction == "short" and trend["direction"] == "conflict":
        conflicts += 1

    if conflicts:
        opposing_strong = (
            "strong_bearish" in {trend["daily"], trend["weekly"]}
            if direction == "long"
            else "strong_bullish" in {trend["daily"], trend["weekly"]}
        )
        if opposing_strong:
            detail = (
                f"{direction.upper()} setup rejected: 1D/1W regime is "
                f"{trend['daily']}/{trend['weekly']} (strong opposition)."
            )
            gates.append(_gate("higher_timeframe_permission", FAILED, detail))
            reasons_against.append(detail)
            return base
        detail = (
            f"Higher timeframes are mixed (1D={trend['daily']}, 1W={trend['weekly']}); "
            "the setup needs alignment before entry."
        )
        gates.append(_gate("higher_timeframe_permission", WAIVED, detail))
        reasons_against.append(detail)
    else:
        gates.append(
            _gate(
                "higher_timeframe_permission",
                PASSED,
                f"Higher-timeframe direction {trend['direction']} agrees with the {direction} setup.",
            )
        )
        reasons_for.append(f"Higher timeframes agree with the {direction} setup.")

    # --- gate 5: hourly evidence -------------------------------------------
    hourly_view = _hourly_view(hourly, direction=direction)
    hourly_ok = False
    hourly_opposing = False
    if not hourly_view["available"]:
        gates.append(_gate("hourly_evidence", FAILED, "1H data is unavailable."))
        reasons_against.append("1H evidence unavailable.")
    elif hourly_view["supporting_patterns"]:
        hourly_ok = True
        names = ", ".join(sorted({p["name"] for p in hourly_view["supporting_patterns"]}))
        gates.append(_gate("hourly_evidence", PASSED, f"Confirmed 1H pattern(s): {names}."))
        reasons_for.append(f"Confirmed 1H candlestick evidence: {names}.")
    elif hourly_view["opposing_patterns"]:
        hourly_opposing = True
        names = ", ".join(sorted({p["name"] for p in hourly_view["opposing_patterns"]}))
        gates.append(_gate("hourly_evidence", WAIVED, f"1H pattern(s) oppose: {names}."))
        reasons_against.append(f"1H candlestick evidence opposes the setup: {names}.")
    elif hourly_view["provisional_patterns"]:
        names = ", ".join(sorted({p["name"] for p in hourly_view["provisional_patterns"]}))
        gates.append(_gate("hourly_evidence", WAIVED, f"Only provisional 1H pattern(s): {names}."))
        reasons_against.append(f"1H pattern(s) {names} are not yet confirmed.")
    else:
        structure = hourly_view.get("structure") or {}
        structure_trend = structure.get("trend")
        expected = "up" if direction == "long" else "down"
        if structure_trend == expected:
            hourly_ok = True
            gates.append(_gate("hourly_evidence", PASSED, f"1H structure is {structure_trend}."))
            reasons_for.append(f"1H market structure is {structure_trend}.")
        else:
            gates.append(
                _gate(
                    "hourly_evidence",
                    WAIVED,
                    f"No confirmed 1H pattern; structure is {structure_trend or 'unknown'}.",
                )
            )
            reasons_against.append("No confirmed 1H pattern supporting the setup.")

    # --- gate 6: dependency -------------------------------------------------
    dep_overall = (dependency or {}).get("overall") or {}
    dependency_ok = False
    dependency_issue = False
    if not dep_overall.get("available"):
        detail = dep_overall.get("reason") or "Benchmark dependency data is unavailable."
        gates.append(_gate("market_dependency", FAILED, detail))
        reasons_against.append(
            f"NIFTY 50 dependency data is unavailable: {detail}"
        )
        return base
    else:
        relative = dep_overall.get("relative_label")
        correlation = dep_overall.get("correlation_strength")
        aligned = int(dep_overall.get("trend_aligned_timeframes") or 0)
        detail = (
            f"Relative strength {relative} (avg "
            f"{dep_overall.get('relative_strength_pct')}%), correlation {correlation}, "
            f"aligned timeframes {aligned}."
        )
        opposing_relative = (direction == "long" and relative == "underperforming") or (
            direction == "short" and relative == "outperforming"
        )
        if opposing_relative and correlation in {"strong", "moderate"}:
            gates.append(_gate("market_dependency", WAIVED, detail))
            reasons_against.append(f"Stock is {relative} versus NIFTY 50 with {correlation} correlation.")
            dependency_issue = True
        else:
            dependency_ok = True
            gates.append(_gate("market_dependency", PASSED, detail))
            reasons_for.append(f"Market dependency neutral/supportive ({relative}).")

    # --- gate 7: execution (1m) --------------------------------------------
    execution_bias = (execution or {}).get("bias")
    execution_ok = False
    execution_opposing = False
    expected_exec = "bullish" if direction == "long" else "bearish"
    if not execution or execution.get("status") != "ok":
        gates.append(_gate("execution", WAIVED, "1m execution data unavailable; entry timing unconfirmed."))
        reasons_against.append("1m execution data unavailable.")
    elif execution_bias == expected_exec:
        execution_ok = True
        gates.append(
            _gate("execution", PASSED, f"1m momentum confirms ({execution.get('detail')}).")
        )
        reasons_for.append(f"1m execution confirms: {execution.get('detail')}.")
    elif execution_bias in {"bullish", "bearish"}:
        execution_opposing = True
        gates.append(
            _gate("execution", WAIVED, f"1m momentum opposes ({execution.get('detail')}).")
        )
        reasons_against.append(f"1m momentum opposes entry: {execution.get('detail')}.")
    else:
        gates.append(_gate("execution", WAIVED, "1m momentum is neutral; entry timing unconfirmed."))
        reasons_against.append("1m momentum is neutral.")

    # --- confluence score (rule checklist, never a probability) ------------
    trend_component = 1.0 if trend["direction"] in {"bullish", "bearish"} else 0.5
    if conflicts:
        trend_component = 0.0
    components = {
        "trend": trend_component,
        "hourly": 1.0 if hourly_ok else 0.0,
        "dependency": 1.0 if dependency_ok else 0.0,
        "setup": setup_score,
        "execution": 1.0 if execution_ok else 0.0,
    }
    confluence = int(round(sum(components[key] * WEIGHTS[key] for key in WEIGHTS)))
    base["confluence_score"] = max(0, min(100, confluence))
    base["score_components"] = {key: round(value, 4) for key, value in components.items()}
    base["direction"] = direction

    levels = {
        "entry": best.get("entry"),
        "entry_zone": best.get("entry_zone"),
        "stop_loss": best.get("stop_loss"),
        "target_1": best.get("target_1"),
        "target_2": best.get("target_2"),
        "risk_reward": best.get("risk_reward"),
        "risk_per_share": best.get("risk_per_share"),
        "atr14": best.get("atr14"),
    }
    base["levels"] = levels
    base["invalidation"] = best.get("invalidation")
    base["expires_at"] = best.get("expires_at")
    base["setup"] = best

    # --- final decision ----------------------------------------------------
    if conflicts or hourly_opposing or dependency_issue or execution_opposing:
        base["decision"] = WAIT
        base["wait_trigger"] = (
            f"Wait for alignment; setup trigger near {best.get('entry')} "
            f"(stop {best.get('stop_loss')})."
        )
        return base

    if not hourly_ok or not dependency_ok or not execution_ok:
        base["decision"] = WAIT
        base["wait_trigger"] = (
            f"Wait for 1H confirmation / execution momentum near {best.get('entry')}."
        )
        return base

    base["decision"] = BUY if direction == "long" else SELL
    return base
