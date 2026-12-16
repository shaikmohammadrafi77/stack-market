"""Grounded chart assistant.

Answers are assembled only from the supplied context (real prices, regime,
decision gates, forecast, news). When a fact is missing the assistant says so
instead of inventing an observation. Annotations are optional chart overlays the
user can accept, hide or remove in the UI.
"""

from __future__ import annotations

from typing import Any


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}"
    return str(value)


def _intent(question: str) -> str:
    q = (question or "").lower()
    if "forecast" in q or "15 min" in q or "15-min" in q or "next 15" in q:
        return "forecast"
    if "trap" in q:
        return "trap"
    if "breakout" in q or "breakdown" in q:
        return "breakout"
    if "news" in q:
        return "news"
    if "entry" in q or "stop" in q or "target" in q:
        return "levels"
    if "reject" in q or "no trade" in q or "why" in q and "signal" in q:
        return "rejection"
    if "trend" in q or "bullish" in q or "bearish" in q or "direction" in q:
        return "trend"
    if "candle" in q:
        return "candles"
    return "summary"


def answer_question(question: str, *, context: dict[str, Any]) -> dict[str, Any]:
    ticker = context.get("ticker") or "instrument"
    timeframe = context.get("timeframe") or "n/a"
    price = context.get("price")
    analysis = context.get("analysis") or {}
    decision = analysis.get("decision") or {}
    forecast = context.get("forecast") or {}
    news = context.get("news") or {}
    traps = context.get("traps") or []
    validation = context.get("validation") or {}

    facts: list[str] = []
    annotations: list[dict[str, Any]] = []
    unavailable: list[str] = []
    intent = _intent(question)

    levels = decision.get("levels") or {}
    entry = levels.get("entry")
    stop = levels.get("stop_loss")
    target_1 = levels.get("target_1")
    target_2 = levels.get("target_2")
    rr = levels.get("risk_reward")

    if entry is not None:
        annotations.append(
            {
                "type": "trade",
                "label": f"AI {decision.get('direction') or ''} plan".strip(),
                "entry": entry,
                "entry_zone": levels.get("entry_zone"),
                "stop": stop,
                "target_1": target_1,
                "target_2": target_2,
                "strategy": (decision.get("setup") or {}).get("setup_type"),
            }
        )
    daily_levels = (
        ((analysis.get("long_term") or {}).get("timeframes") or {}).get("1D") or {}
    ).get("levels") or []
    for level in daily_levels[:6]:
        annotations.append(
            {
                "type": "horizontal",
                "price": level.get("price"),
                "label": f"Daily {level.get('kind', 'level')}",
            }
        )
    if forecast.get("expected_range"):
        annotations.append(
            {
                "type": "range",
                "label": "15m ATR range",
                "low": forecast["expected_range"].get("low"),
                "high": forecast["expected_range"].get("high"),
            }
        )

    if intent == "forecast":
        if forecast.get("status") == "ok":
            answer = (
                f"15-minute scenario for {ticker} ({timeframe}): {forecast.get('direction')} bias, "
                f"vote score {forecast.get('score')}. Expected range "
                f"{_fmt(forecast.get('expected_range', {}).get('low'))} - "
                f"{_fmt(forecast.get('expected_range', {}).get('high'))} around the last close "
                f"{_fmt(forecast.get('base_close'))}. Confidence: "
                f"{forecast.get('confidence_status')}."
            )
            facts.extend(
                [
                    f"Supporting evidence: {len(forecast.get('supporting_evidence') or [])} factor(s).",
                    f"Opposing evidence: {len(forecast.get('opposing_evidence') or [])} factor(s).",
                    f"Invalidation: {forecast.get('invalidation')}",
                ]
            )
        else:
            answer = f"The 15-minute forecast is unavailable: {forecast.get('reason', 'no data')}."
            unavailable.append("15-minute forecast")
    elif intent == "trend":
        regime = validation.get("regime") or {}
        answer = (
            f"{ticker} on {timeframe}: regime {regime.get('regime_label') or regime.get('regime') or 'unavailable'} "
            f"(ADX {_fmt(regime.get('adx'))}, +DI {_fmt(regime.get('plus_di'))}, "
            f"-DI {_fmt(regime.get('minus_di'))}). Trend: "
            f"{regime.get('trend_direction') or 'unavailable'}. Decision: {decision.get('decision') or 'unavailable'}."
        )
        facts.append(f"EMA200 slope: {_fmt(regime.get('ema200_slope_pct'))}%.")
    elif intent == "breakout":
        structure = ((analysis.get("long_term") or {}).get("timeframes") or {}).get("1D") or {}
        breakout = structure.get("breakout") or {}
        answer = (
            f"1D breakout status: {breakout.get('direction') or 'no breakout'}; "
            f"close {_fmt(breakout.get('close'))} vs prior high {_fmt(breakout.get('prior_high'))} "
            f"and prior low {_fmt(breakout.get('prior_low'))}. Volume ratio "
            f"{_fmt(breakout.get('volume_ratio'))} (confirmed: {breakout.get('volume_confirmed')})."
        )
        if not breakout:
            unavailable.append("1D breakout detail")
    elif intent == "trap":
        if traps:
            answer = f"{len(traps)} possible trap pattern(s) were detected on intraday candles."
            for trap in traps[:4]:
                facts.append(
                    f"{trap.get('trap_type')}: {trap.get('what_happened')} "
                    f"Volume sufficient: {trap.get('volume_sufficient')}; "
                    f"reversal confirmed: {trap.get('reversal_confirmed')}."
                )
        else:
            answer = "No possible bull/bear trap pattern was detected in the current intraday evidence."
    elif intent == "news":
        items = news.get("items") or []
        if news.get("status") in {"OK", "PARTIAL"} and items:
            answer = f"{len(items)} news item(s) are available; the most recent are listed below."
            for item in items[:5]:
                facts.append(
                    f"[{item.get('sentiment')}/{item.get('impact')}] {item.get('headline')} "
                    f"- {item.get('source')} at {item.get('published_at')}"
                )
        else:
            answer = (
                "News is unavailable: no genuine news source is configured or reachable. "
                "I will not invent headlines."
            )
            unavailable.append("news feed")
    elif intent == "levels":
        if entry is not None:
            answer = (
                f"AI plan for {ticker}: entry {_fmt(entry)}"
                f"{' zone ' + str(levels.get('entry_zone')) if levels.get('entry_zone') else ''}, "
                f"stop {_fmt(stop)}, T1 {_fmt(target_1)}, T2 {_fmt(target_2)}, R:R {_fmt(rr)}. "
                f"Status: {decision.get('decision')}. "
                + ("WAITING FOR ENTRY." if decision.get("decision") in {"WAIT", "NO TRADE"} else "")
            )
        else:
            answer = (
                f"No validated entry level exists for {ticker}; decision is "
                f"{decision.get('decision') or 'unavailable'}. WAITING FOR ENTRY / NO TRADE."
            )
            unavailable.append("AI entry level")
    elif intent == "rejection":
        reasons = decision.get("reasons_against") or []
        gates = [
            gate
            for gate in (decision.get("gates") or [])
            if gate.get("status") in {"failed", "waived"}
        ]
        if reasons or gates:
            answer = f"The setup was not approved: {decision.get('decision')}."
            facts.extend(reasons[:5])
            facts.extend(f"{gate.get('gate')}: {gate.get('detail')}" for gate in gates[:5])
        else:
            answer = (
                f"No rejection detail is available; decision is "
                f"{decision.get('decision') or 'unavailable'}."
            )
            unavailable.append("rejection detail")
    elif intent == "candles":
        candles = context.get("candles") or []
        if candles:
            answer = "Last five completed candles (O/H/L/C/V):"
            for candle in candles[-5:]:
                facts.append(
                    f"{candle.get('timestamp')}: {_fmt(candle.get('open'))} / "
                    f"{_fmt(candle.get('high'))} / {_fmt(candle.get('low'))} / "
                    f"{_fmt(candle.get('close'))} / {_fmt(candle.get('volume'), 0)}"
                )
        else:
            answer = "Candle detail is unavailable for the selected timeframe."
            unavailable.append("candles")
    else:
        answer = (
            f"{ticker} on {timeframe}: live/last price {_fmt(price)}. "
            f"Decision {decision.get('decision') or 'unavailable'} "
            f"(confluence {_fmt(decision.get('confluence_score'), 0)}). "
            f"15-minute forecast {forecast.get('direction') or 'unavailable'}. "
            f"News {news.get('status') or 'unavailable'}."
        )

    facts.insert(0, f"Grounded on {ticker} {timeframe}; last data price {_fmt(price)}.")

    return {
        "intent": intent,
        "answer": answer,
        "facts": facts,
        "annotations": annotations,
        "unavailable": unavailable,
        "grounded_on": {
            "ticker": ticker,
            "timeframe": timeframe,
            "price": price,
            "has_analysis": bool(analysis),
            "has_forecast": bool(forecast),
            "news_status": news.get("status"),
        },
        "disclaimer": (
            "Educational assistant. It explains supplied data and never guarantees a price or profit."
        ),
    }
