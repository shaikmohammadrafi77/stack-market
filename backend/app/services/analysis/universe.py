"""Live NIFTY 50 universe and verified Upstox instrument-key resolution.

The constituent list is fetched from NSE's official index archive. If that fetch
fails we say so; we do not ship a hard-coded "current" list that would silently
become stale.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any, Final

import requests

logger = logging.getLogger(__name__)

NIFTY50_CSV_URLS: Final[tuple[str, ...]] = (
    "https://archives.nseindia.com/content/indices/ind_nifty50list.csv",
    "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
)
INSTRUMENT_MASTER_URL: Final[str] = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
USER_AGENT: Final[str] = "Mozilla/5.0 (compatible; stock-predictor-research/1.0)"

UNIVERSE_TTL_SECONDS: Final[int] = 24 * 60 * 60
MASTER_TTL_SECONDS: Final[int] = 24 * 60 * 60
FAILURE_TTL_SECONDS: Final[int] = 5 * 60

# Index benchmarks verified against the Upstox NSE instrument master
# (segment NSE_INDEX). Yahoo symbols are the long-standing public aliases.
INDEX_ALIASES: Final[dict[str, dict[str, str]]] = {
    "^NSEI": {"upstox": "NSE_INDEX|Nifty 50", "yahoo": "^NSEI", "name": "NIFTY 50"},
    "^NSEBANK": {"upstox": "NSE_INDEX|Nifty Bank", "yahoo": "^NSEBANK", "name": "BANK NIFTY"},
    "^CNXIT": {"upstox": "NSE_INDEX|Nifty IT", "yahoo": "^CNXIT", "name": "NIFTY IT"},
    "^CNXAUTO": {"upstox": "NSE_INDEX|Nifty Auto", "yahoo": "^CNXAUTO", "name": "NIFTY AUTO"},
    "^CNXPHARMA": {"upstox": "NSE_INDEX|Nifty Pharma", "yahoo": "^CNXPHARMA", "name": "NIFTY PHARMA"},
    "^CNXFMCG": {"upstox": "NSE_INDEX|Nifty FMCG", "yahoo": "^CNXFMCG", "name": "NIFTY FMCG"},
    "^CNXMETAL": {"upstox": "NSE_INDEX|Nifty Metal", "yahoo": "^CNXMETAL", "name": "NIFTY METAL"},
    "^CNXENERGY": {"upstox": "NSE_INDEX|Nifty Energy", "yahoo": "^CNXENERGY", "name": "NIFTY ENERGY"},
    "^CNXREALTY": {"upstox": "NSE_INDEX|Nifty Realty", "yahoo": "^CNXREALTY", "name": "NIFTY REALTY"},
}

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


class UniverseUnavailable(RuntimeError):
    """Raised when the live constituent list cannot be obtained."""


def clear_cache() -> None:
    with _guard:
        _cache.clear()


def _lock_for(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def _cached(key: str, ttl: int, loader: Any) -> Any:
    with _guard:
        item = _cache.get(key)
    if item is not None and time.time() < item[0]:
        return item[1]
    with _lock_for(key):
        with _guard:
            item = _cache.get(key)
        if item is not None and time.time() < item[0]:
            return item[1]
        value = loader()
        with _guard:
            _cache[key] = (time.time() + ttl, value)
        return value


def fetch_nifty50(*, force: bool = False) -> dict[str, Any]:
    """Return current NIFTY 50 constituents from the NSE archive."""

    def load() -> dict[str, Any]:
        errors: list[str] = []
        for url in NIFTY50_CSV_URLS:
            try:
                response = requests.get(
                    url,
                    timeout=20,
                    headers={"User-Agent": USER_AGENT, "Accept": "text/csv,*/*"},
                )
                response.raise_for_status()
                text = response.content.decode("utf-8-sig", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                items: list[dict[str, Any]] = []
                for row in reader:
                    symbol = (row.get("Symbol") or "").strip().upper()
                    if not symbol:
                        continue
                    items.append(
                        {
                            "symbol": symbol,
                            "ticker": f"{symbol}.NS",
                            "name": (row.get("Company Name") or "").strip(),
                            "industry": (row.get("Industry") or "").strip(),
                            "series": (row.get("Series") or "").strip(),
                            "isin": (row.get("ISIN Code") or "").strip(),
                        }
                    )
                if not items:
                    errors.append(f"{url}: empty constituent list")
                    continue
                return {
                    "index": "NIFTY 50",
                    "items": items,
                    "symbols": [item["symbol"] for item in items],
                    "tickers": [item["ticker"] for item in items],
                    "count": len(items),
                    "source": url,
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "as_of": "live NSE archive file (constituents change via index reviews)",
                }
            except Exception as exc:  # noqa: BLE001 - try the next official URL
                errors.append(f"{url}: {exc}")
                logger.warning("NIFTY 50 fetch failed from %s: %s", url, exc)
        raise UniverseUnavailable(
            "Could not fetch the current NIFTY 50 constituent list from NSE. "
            + " | ".join(errors)
        )

    if force:
        with _guard:
            _cache.pop("nifty50", None)
    return _cached("nifty50", UNIVERSE_TTL_SECONDS, load)


def _download_master() -> dict[str, str]:
    response = requests.get(INSTRUMENT_MASTER_URL, timeout=60)
    response.raise_for_status()
    payload = json.loads(gzip.decompress(response.content))
    mapping: dict[str, str] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        if item.get("segment") != "NSE_EQ":
            continue
        symbol = str(item.get("trading_symbol") or "").strip().upper()
        key = item.get("instrument_key")
        if symbol and key and symbol not in mapping:
            mapping[symbol] = str(key)
    return mapping


def instrument_master(*, force: bool = False) -> dict[str, str]:
    """Return NSE equity trading symbol -> Upstox instrument key (24h cache)."""

    def load() -> dict[str, str]:
        try:
            return _download_master()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Upstox instrument master unavailable: %s", exc)
            raise UniverseUnavailable(
                f"Could not download the Upstox NSE instrument master: {exc}"
            ) from exc

    if force:
        with _guard:
            _cache.pop("nse_master", None)
    try:
        return _cached("nse_master", MASTER_TTL_SECONDS, load)
    except UniverseUnavailable:
        with _guard:
            _cache["nse_master"] = (time.time() + FAILURE_TTL_SECONDS, {})
        return {}


def instrument_key_for(ticker: str) -> str | None:
    """Resolve a verified Upstox instrument key, or ``None`` when unknown.

    Resolution order: known app mappings, index aliases, then the cached NSE
    instrument master (network). Unknown tickers return ``None`` instead of a
    guessed key.
    """
    from app.services.providers.upstox_provider import TICKER_TO_INSTRUMENT_KEY

    normalized = (ticker or "").strip().upper()
    if not normalized:
        return None

    alias = INDEX_ALIASES.get(normalized)
    if alias:
        return alias["upstox"]

    known = TICKER_TO_INSTRUMENT_KEY.get(normalized)
    if known:
        return known
    if "." not in normalized and not normalized.startswith("^"):
        known = TICKER_TO_INSTRUMENT_KEY.get(f"{normalized}.NS")
        if known:
            return known

    symbol = normalized[:-3] if normalized.endswith(".NS") else normalized
    if not symbol or symbol.startswith("^"):
        return None
    return instrument_master().get(symbol)
