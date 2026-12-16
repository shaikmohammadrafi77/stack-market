"""NIFTY 50 scanner with bounded concurrency.

The scan is deliberately bounded: option-chain-grade latency is not required and
provider rate limits are finite. The response states exactly which symbols were
scanned and which failed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.services.analysis.service import AnalysisService
from app.services.analysis.universe import fetch_nifty50

logger = logging.getLogger(__name__)

DEFAULT_SCAN_LIMIT = 12
DEFAULT_WORKERS = 3
MAX_WORKERS = 4
MAX_RESULTS = 50


def _rank_key(item: dict[str, Any]) -> tuple:
    decision = item.get("decision")
    priority = {"BUY": 0, "SELL": 0, "WAIT": 1, "NO TRADE": 2}.get(decision, 3)
    return (
        priority,
        -int(item.get("confluence_score") or 0),
        item.get("ticker") or "",
    )


def scan_nifty50(
    service: AnalysisService,
    *,
    limit: int = DEFAULT_SCAN_LIMIT,
    symbols: list[str] | None = None,
    max_symbols: int | None = None,
    workers: int = DEFAULT_WORKERS,
    analyze: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    universe = fetch_nifty50()
    available = {(item["symbol"]): item for item in universe["items"]}

    if symbols:
        requested = [symbol.strip().upper() for symbol in symbols if symbol.strip()]
        unknown = [symbol for symbol in requested if symbol not in available]
        if unknown:
            raise ValueError(
                "Symbols are not current NIFTY 50 constituents: " + ", ".join(sorted(unknown))
            )
        targets = requested
    else:
        cap = max_symbols or DEFAULT_SCAN_LIMIT
        targets = universe["symbols"][: max(1, min(cap, len(universe["symbols"])))]

    limit = max(1, min(int(limit), MAX_RESULTS))
    workers = max(1, min(int(workers), MAX_WORKERS))

    analyzer = analyze or (lambda symbol: service.analyze(f"{symbol}.NS"))

    results: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    def run(symbol: str) -> dict[str, Any]:
        payload = analyzer(symbol)
        decision = payload.get("decision") or {}
        long_term = payload.get("long_term") or {}
        daily = (long_term.get("timeframes") or {}).get("1D") or {}
        indicators = daily.get("indicators") or {}
        close = daily.get("close") or payload.get("price")
        ema20 = indicators.get("ema20")
        return {
            "symbol": symbol,
            "ticker": f"{symbol}.NS",
            "name": available[symbol]["name"],
            "industry": available[symbol]["industry"],
            "price": payload.get("price"),
            "decision": decision.get("decision"),
            "direction": decision.get("direction"),
            "confluence_score": decision.get("confluence_score"),
            "confidence": decision.get("confidence"),
            "confidence_status": decision.get("confidence_status"),
            "regime_1d": daily.get("regime"),
            "trend_1d": daily.get("score"),
            "relative_strength": (
                (payload.get("dependency") or {}).get("overall") or {}
            ).get("relative_label"),
            "relative_strength_pct": (
                (payload.get("dependency") or {}).get("overall") or {}
            ).get("relative_strength_pct"),
            "setup_type": (decision.get("setup") or {}).get("setup_type"),
            "risk_reward": (decision.get("setup") or {}).get("risk_reward"),
            "volume_ratio": (decision.get("setup") or {}).get("volume_ratio"),
            "above_ema20": bool(
                close is not None
                and ema20 is not None
                and float(close) > float(ema20)
            ),
            "data_quality_ok": bool((payload.get("data_quality") or {}).get("ok")),
            "reasons": (decision.get("reasons_for") or [])[:3],
            "blockers": (decision.get("reasons_against") or [])[:3],
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run, symbol): symbol for symbol in targets}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # noqa: BLE001 - reported per symbol
                logger.warning("Scanner failed for %s: %s", symbol, exc)
                failures.append({"symbol": symbol, "error": str(exc)})

    results.sort(key=_rank_key)
    scanned = len(results)
    above = sum(1 for item in results if item["above_ema20"])
    breadth = {
        "scanned": scanned,
        "above_ema20": above,
        "above_ema20_pct": round(above / scanned * 100.0, 2) if scanned else None,
        "note": "Breadth is computed only over the scanned subset.",
    }

    decision_counts: dict[str, int] = {}
    for item in results:
        key = str(item.get("decision"))
        decision_counts[key] = decision_counts.get(key, 0) + 1

    return {
        "index": "NIFTY 50",
        "universe_count": universe["count"],
        "universe_source": universe["source"],
        "universe_fetched_at": universe["fetched_at"],
        "as_of_note": universe["as_of"],
        "scanned": scanned,
        "requested": len(targets),
        "partial": scanned < universe["count"],
        "scanned_symbols": targets,
        "failures": failures,
        "breadth": breadth,
        "decision_counts": decision_counts,
        "items": results[:limit],
        "full_results": results,
        "note": (
            "Ranking is by decision priority then rule-based confluence score; it is "
            "not a probability of success. Scans are bounded for latency and rate limits."
        ),
    }
