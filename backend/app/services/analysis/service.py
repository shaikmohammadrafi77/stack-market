"""Application service that glues market data to the analysis engine."""

from __future__ import annotations

import threading
import time
from typing import Any

import pandas as pd

from app.core.config import Settings
from app.services.analysis.backtest import (
    BacktestConfig,
    chronological_split,
    run_backtest,
    walk_forward,
)
from app.services.analysis.agent_plan import build_agent_plan
from app.services.analysis.engine import build_analysis, build_frames_from_raw
from app.services.analysis.data_quality import assess_candles
from app.services.analysis.engine_backtest import EngineBacktestConfig, run_engine_backtest
from app.services.analysis.forecast import forecast_15m
from app.services.analysis.market_data import MarketDataService
from app.services.analysis.mtf_agents import (
    confluence_panel,
    execution_agent,
    higher_timeframe_agent,
    intraday_agent,
)
from app.services.analysis.news import fetch_news
from app.services.analysis.assistant import answer_question
from app.services.analysis.patterns import analyze_latest_candle, detect_patterns
from app.services.analysis.structure import support_resistance
from app.services.analysis.trading_system import market_regime, multi_timeframe_report
from app.services.analysis.timeframes import (
    TIMEFRAME_LABELS,
    TIMEFRAME_RESPONSIBILITY,
    annotate_candle_state,
    ensure_timeframe,
    validate_ohlcv,
)

ANALYSIS_TTL_SECONDS = 30


def _frame_from_bundle(bundle: dict[str, Any] | None) -> dict[str, pd.DataFrame]:
    if not bundle:
        return {}
    daily = bundle.get("daily")
    five = bundle.get("five_minute")
    one = bundle.get("one_minute")
    if daily is None or len(daily) == 0:
        return {}
    return build_frames_from_raw(
        daily=daily,
        five_minute=five,
        one_minute=one,
    )


class AnalysisService:
    """Cached, provider-agnostic analysis facade used by the API routes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.market = MarketDataService(settings)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._guard = threading.Lock()

    def clear_cache(self) -> None:
        with self._guard:
            self._cache.clear()

    # -- analysis ----------------------------------------------------------
    def analyze(self, ticker: str, *, sector: str | None = None) -> dict[str, Any]:
        key = f"{ticker.upper()}|{sector or ''}"
        with self._guard:
            cached = self._cache.get(key)
            if cached and time.time() < cached[0]:
                payload = dict(cached[1])
                payload["cache_hit"] = True
                return payload

        bundle = self.market.load_analysis_bundle(ticker)
        frames = _frame_from_bundle(bundle)
        benchmark_frames = _frame_from_bundle(bundle.get("benchmark"))

        sector_frames: dict[str, pd.DataFrame] | None = None
        sector_name: str | None = None
        if sector:
            from app.services.analysis.universe import INDEX_ALIASES

            alias = INDEX_ALIASES.get(sector.strip().upper())
            if alias is None:
                raise ValueError(
                    f"Unknown sector benchmark '{sector}'. Supported: "
                    + ", ".join(sorted(INDEX_ALIASES))
                )
            sector_name = alias["name"]
            try:
                sector_bundle = self.market.load_analysis_bundle(sector, include_benchmark=False)
                sector_frames = _frame_from_bundle(sector_bundle)
            except Exception:  # noqa: BLE001 - sector data is optional context
                sector_frames = None

        payload = build_analysis(
            ticker,
            frames=frames,
            benchmark_frames=benchmark_frames,
            sector_frames=sector_frames,
            sector_name=sector_name,
            market_open=bool(bundle["market"]["market_open"]),
            source_meta={
                **bundle.get("source", {}),
                "errors": bundle.get("errors", {}),
                "cache": {
                    "analysis_ttl_seconds": ANALYSIS_TTL_SECONDS,
                },
            },
            benchmark_ticker=bundle.get("benchmark_ticker"),
            benchmark_note=bundle.get("benchmark_note"),
        )
        payload["market"] = bundle["market"]
        payload["cache_hit"] = False
        with self._guard:
            self._cache[key] = (time.time() + ANALYSIS_TTL_SECONDS, payload)
        return payload

    # -- candles -----------------------------------------------------------
    def candles(
        self, ticker: str, *, timeframe: str = "1H", limit: int = 300
    ) -> dict[str, Any]:
        key = ensure_timeframe(timeframe)
        bundle = self.market.load_analysis_bundle(ticker, include_benchmark=False)
        frames = _frame_from_bundle(bundle)
        frame = frames.get(key)
        if frame is None or len(frame) == 0:
            raise ValueError(f"{TIMEFRAME_LABELS[key]} candles are unavailable for '{ticker}'.")
        market_open = bool(bundle["market"]["market_open"])
        frame = validate_ohlcv(frame)
        frame = annotate_candle_state(frame, key, market_open=market_open)
        frame = frame.tail(max(10, min(limit, 1500)))
        levels = support_resistance(frame)
        provisional_last = bool(len(frame) and not bool(frame["completed"].iloc[-1]))
        patterns = detect_patterns(
            frame,
            support_levels=levels["supports"],
            resistance_levels=levels["resistances"],
            provisional_last=provisional_last,
        )
        latest_candle = analyze_latest_candle(
            frame,
            support_levels=levels["supports"],
            resistance_levels=levels["resistances"],
            provisional=provisional_last,
        )
        five = bundle.get("five_minute")
        one = bundle.get("one_minute")
        return {
            "ticker": ticker,
            "timeframe": key,
            "label": TIMEFRAME_LABELS[key],
            "responsibility": TIMEFRAME_RESPONSIBILITY[key],
            "rows": int(len(frame)),
            "timezone": "Asia/Kolkata (exchange session); timestamps returned as UTC",
            "latest_candle_time": pd.Timestamp(frame["timestamp"].iloc[-1]).isoformat(),
            "completed_rows": int(frame["completed"].sum()),
            "forming_rows": int((~frame["completed"]).sum()),
            "candles": [
                {
                    "timestamp": pd.Timestamp(row["timestamp"]).isoformat(),
                    "open": round(float(row["open"]), 4),
                    "high": round(float(row["high"]), 4),
                    "low": round(float(row["low"]), 4),
                    "close": round(float(row["close"]), 4),
                    "volume": round(float(row["volume"]), 4),
                    "completed": bool(row["completed"]),
                }
                for _, row in frame.iterrows()
            ],
            "levels": levels,
            "patterns": patterns,
            "latest_candle": latest_candle,
            "market": bundle["market"],
            "source": bundle.get("source", {}),
            "cache": {
                "daily_hit": bool(bundle["daily"].attrs.get("cache_hit")),
                "five_minute_hit": bool(five is not None and five.attrs.get("cache_hit")),
                "one_minute_hit": bool(one is not None and one.attrs.get("cache_hit")),
                "note": "Raw Upstox responses are cached by MarketDataService with TTLs; "
                "no synthetic candles are cached or served.",
            },
        }

    # -- trading-system validation ----------------------------------------
    def validation(
        self,
        ticker: str,
        *,
        timeframe: str = "1D",
        equity: float = 100_000.0,
        risk_pct: float = 1.0,
        instrument_type: str | None = None,
    ) -> dict[str, Any]:
        """Rules-based engine validation with explicit data-quality status."""
        key = ensure_timeframe(timeframe)
        bundle = self.market.load_analysis_bundle(ticker, include_benchmark=False)
        frames = _frame_from_bundle(bundle)
        frame = frames.get(key)
        if frame is None or len(frame) == 0:
            raise ValueError(
                f"{TIMEFRAME_LABELS[key]} candles are unavailable for '{ticker}'."
            )
        market_open = bool(bundle["market"]["market_open"])
        source_meta = bundle.get("source") or {}
        provider = source_meta.get("provider") or source_meta.get("daily") or "configured provider"
        kind = instrument_type or ("index" if ticker.startswith("^") else "stock")

        quality = assess_candles(
            frame,
            timeframe=key,
            market_open=market_open,
            provider=str(provider),
            exchange="NSE",
            instrument=ticker,
        )
        regime = market_regime(frame, timeframe=key, market_open=market_open)
        report = multi_timeframe_report(
            frames,
            instrument_type=kind,
            decision_timeframe=key,
            data_status=quality["status"],
            equity=equity,
            risk_pct=risk_pct,
        )
        daily = frames.get("1D")
        backtest: dict[str, Any]
        if daily is not None and len(daily) > 230:
            backtest = run_engine_backtest(
                daily,
                config=EngineBacktestConfig(),
                volume_reliable=kind != "index",
                label="daily_engine_backtest",
            )
        else:
            backtest = {
                "available": False,
                "reason": "Not enough daily history for the engine backtest.",
            }

        return {
            "ticker": ticker,
            "timeframe": key,
            "instrument_type": kind,
            "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
            "source": source_meta,
            "market": bundle["market"],
            "data_quality": quality,
            "regime": regime,
            "multi_timeframe": report,
            "decision": report["decision"],
            "backtest": backtest,
            "risk_parity": {
                "available": False,
                "reasons": [
                    "Risk parity requires at least four holdings with aligned return history.",
                    "This endpoint validates one instrument; a single-asset book cannot satisfy the 25% contribution cap.",
                ],
                "implementation": "app.services.analysis.position_sizing.risk_parity",
            },
            "limits": {
                "max_concurrent_risk_pct": 2.0,
                "max_risk_per_trade_pct": 2.0,
                "minimum_reward_to_risk": 2.0,
                "real_money_execution": False,
            },
            "disclaimer": (
                "Educational research tool, not financial advice. Historical statistics do not "
                "predict future accuracy. NO TRADE is a valid outcome."
            ),
        }

    # -- AI trading desk ---------------------------------------------------
    def forecast(self, ticker: str) -> dict[str, Any]:
        """15-minute scenario from completed candles, never a probability."""
        bundle = self.market.load_analysis_bundle(ticker, include_benchmark=False)
        frames = _frame_from_bundle(bundle)
        analysis = self.analyze(ticker)
        overall = (analysis.get("long_term") or {}).get("overall") or {}
        htf = overall.get("regime") or "neutral"
        daily_levels = (
            ((analysis.get("long_term") or {}).get("timeframes") or {}).get("1D") or {}
        ).get("levels") or []
        supports = sorted(
            [float(level["price"]) for level in daily_levels if level.get("kind") == "support"],
            reverse=True,
        )
        resistances = sorted(
            [float(level["price"]) for level in daily_levels if level.get("kind") == "resistance"]
        )
        news = fetch_news()
        return forecast_15m(
            frames,
            symbol=ticker,
            higher_timeframe_direction=htf,
            support=supports[0] if supports else None,
            resistance=resistances[0] if resistances else None,
            news=news.get("items") or [],
        )

    def news(self) -> dict[str, Any]:
        """Genuine news only; UNAVAILABLE when no source is configured."""
        return fetch_news()

    def desk(
        self,
        ticker: str,
        *,
        timeframe: str = "5M",
        equity: float = 100_000.0,
        risk_pct: float = 1.0,
    ) -> dict[str, Any]:
        """Composite AI-desk payload: analysis, forecast, news, alerts, confluence."""
        key = ensure_timeframe(timeframe)
        analysis = self.analyze(ticker)
        candles = self.candles(ticker, timeframe=key, limit=240)
        validation = self.validation(
            ticker, timeframe=key, equity=equity, risk_pct=risk_pct
        )
        forecast = self.forecast(ticker)
        news = fetch_news()

        bundle = self.market.load_analysis_bundle(ticker, include_benchmark=False)
        frames = _frame_from_bundle(bundle)
        htf = higher_timeframe_agent(frames)
        intraday = intraday_agent(frames)
        execution = execution_agent(
            frames.get("1MIN"),
            ticker=ticker,
            decision=analysis.get("decision") or {},
            htf=htf,
            intraday=intraday,
            source_meta=bundle.get("source"),
            risk={
                "capital": float(equity),
                "risk_per_trade_pct": float(risk_pct),
                "min_risk_reward": 2.0,
            },
        )
        confluence = confluence_panel(
            htf=htf,
            intraday=intraday,
            execution=execution,
            decision=analysis.get("decision") or {},
        )
        agent_plan = build_agent_plan(
            ticker=ticker,
            timeframe=key,
            frame_5m=frames.get("5M"),
            decision=analysis.get("decision") or {},
            higher_timeframe_regime=(
                ((analysis.get("long_term") or {}).get("overall") or {}).get("regime")
            ),
            intraday=intraday,
            equity=equity,
            risk_pct=risk_pct,
            market_open=bool(bundle["market"]["market_open"]),
            instrument_type=validation.get("instrument_type") or "stock",
        )

        last_candle = candles["candles"][-1] if candles.get("candles") else None
        quality = validation.get("data_quality") or {}
        return {
            "ticker": ticker,
            "timeframe": key,
            "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
            "instrument_type": validation.get("instrument_type"),
            "market": analysis.get("market") or bundle.get("market"),
            "source": analysis.get("source") or bundle.get("source") or {},
            "last_candle_price": {
                "price": None if last_candle is None else last_candle["close"],
                "timestamp": None if last_candle is None else last_candle["timestamp"],
                "provider": quality.get("provider"),
                "exchange": quality.get("exchange"),
                "freshness": quality.get("status"),
                "is_live_tick": False,
                "note": (
                    "Last candle close. The live LTP is streamed separately by the "
                    "backend WebSocket; this value is never labelled LIVE on its own."
                ),
            },
            "data_quality": quality,
            "analysis": analysis,
            "candles": candles,
            "validation": validation,
            "forecast": forecast,
            "news": news,
            "agents": {
                "higher_timeframe": htf,
                "intraday": intraday,
                "execution": execution,
                "confluence": confluence,
            },
            "alerts": execution.get("alerts") or [],
            "traps": intraday.get("possible_traps") or [],
            "agent_plan": agent_plan,
            "risk": {
                "equity": equity,
                "risk_per_trade_pct": risk_pct,
                "max_concurrent_risk_pct": 6.0,
                "live_order_execution": False,
                "note": (
                    "Paper/alerts only. The 6% cap is configurable and enforced by the "
                    "portfolio risk check; unused capacity is not a reason to trade."
                ),
            },
            "disclaimer": (
                "Educational research assistant. No price, news item or profit is guaranteed. "
                "NO TRADE is a valid decision."
            ),
        }

    def chat(self, ticker: str, *, timeframe: str, question: str) -> dict[str, Any]:
        """Answer a chart question using the actual desk payload."""
        desk = self.desk(ticker, timeframe=timeframe)
        context = {
            "ticker": ticker,
            "timeframe": desk["timeframe"],
            "price": (desk.get("last_candle_price") or {}).get("price"),
            "analysis": desk["analysis"],
            "forecast": desk["forecast"],
            "news": desk["news"],
            "traps": desk["traps"],
            "validation": desk["validation"],
            "candles": (desk.get("candles") or {}).get("candles") or [],
        }
        return answer_question(question, context=context)

    # -- backtest ----------------------------------------------------------
    def backtest(self, ticker: str) -> dict[str, Any]:
        daily = self.market.get_daily(ticker)
        full = run_backtest(daily, label="full_sample")
        split = chronological_split(daily)
        walk = walk_forward(daily)
        return {
            "ticker": ticker,
            "source": daily.attrs.get("source"),
            "source_note": daily.attrs.get("source_note"),
            "candles": int(len(daily)),
            "period": {
                "start": pd.Timestamp(daily["timestamp"].iloc[0]).isoformat(),
                "end": pd.Timestamp(daily["timestamp"].iloc[-1]).isoformat(),
            },
            "full_sample": full,
            "chronological_split": split,
            "walk_forward": walk,
            "costs_note": (
                "Brokerage/taxes modelled as 10 bps per side plus 5 bps slippage; "
                "adjust BacktestConfig for a different broker tariff."
            ),
            "limitations": [
                "Daily baseline strategy only; intraday history from providers is too short "
                "for a statistically meaningful nine-timeframe backtest.",
                "Uses the current index/stock universe; delisted constituents are unavailable.",
                "No leverage, no short selling, one position at a time.",
                "Results are specific to the fetched period and cost assumptions.",
            ],
            "config": BacktestConfig().__dict__,
        }
