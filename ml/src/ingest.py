"""Data ingestion helpers (real market data via yfinance with safe fallback).

Primary source: yfinance (Yahoo Finance).
Fallback (development-only): direct Yahoo Finance chart API via requests.

The fallback exists because yfinance can fail in some environments (consent/crumb
endpoint issues). It is NOT a production-grade data feed and must only be used
when APP_ENV/DATA_SOURCE policy allows it.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any
from urllib.parse import quote as url_quote

import pandas as pd
import requests

logger = logging.getLogger(__name__)

# Simple in-process cache: {(ticker, period, interval): (fetched_at_epoch, df)}
_PRICE_CACHE: dict[tuple[str, str, str], tuple[float, pd.DataFrame]] = {}
_YF_KNOWN_BAD_UNTIL: float = 0.0


def clear_price_cache() -> None:
    _PRICE_CACHE.clear()


def _cache_ttl_seconds() -> int:
    try:
        return int(os.getenv("PRICE_CACHE_TTL_SECONDS", "300"))
    except ValueError:
        return 300


def _yf_timeout_seconds() -> int:
    try:
        return int(os.getenv("YF_TIMEOUT_SECONDS", "3"))
    except ValueError:
        return 3


def _env_name() -> str:
    # APP_ENV is used by backend; allow ENV as alias for plain scripts.
    return (os.getenv("APP_ENV") or os.getenv("ENV") or "local").strip().lower()


def _data_source_policy() -> str:
    """Return data-source policy.

    Values:
    - auto: try yfinance, then fallback (only allowed in development)
    - yfinance: yfinance only
    - yahoo_chart: yahoo chart API only (development-only)
    """
    return (os.getenv("DATA_SOURCE") or "auto").strip().lower()


def _fallback_allowed() -> bool:
    env = _env_name()
    # Per project rule: fallback allowed only when ENV=development.
    return env == "development"


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [c[0] for c in df.columns]
    else:
        df = df.copy()
    df = df.reset_index()
    rename = {c: str(c).lower().replace(" ", "_") for c in df.columns}
    df = df.rename(columns=rename)
    if "datetime" in df.columns and "timestamp" not in df.columns:
        df = df.rename(columns={"datetime": "timestamp"})
    if "date" in df.columns and "timestamp" not in df.columns:
        df = df.rename(columns={"date": "timestamp"})
    keep = [c for c in ["timestamp", "open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[keep].copy()
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["timestamp", "close"]).sort_values("timestamp").reset_index(drop=True)
    return df


def _download_yfinance(ticker: str, period: str, interval: str) -> pd.DataFrame:
    """Try yfinance with a short timeout. Raises on failure."""
    global _YF_KNOWN_BAD_UNTIL
    now = time.time()
    if now < _YF_KNOWN_BAD_UNTIL:
        raise RuntimeError("yfinance temporarily disabled after recent failure (cooldown)")

    import yfinance as yf

    timeout = _yf_timeout_seconds()
    last_err: Exception | None = None
    try:
        # Single attempt to keep latency bounded.
        df = yf.download(
            ticker,
            period=period,
            interval=interval,
            progress=False,
            auto_adjust=False,
            threads=False,
            timeout=timeout,
        )
        if df is not None and not df.empty:
            out = _normalize_df(df)
            if not out.empty:
                out.attrs["source"] = "yfinance.download"
                out.attrs["source_note"] = f"Fetched via yfinance.download (timeout={timeout}s)."
                try:
                    info = yf.Ticker(ticker).fast_info
                    currency = info.get("currency") if hasattr(info, "get") else getattr(info, "currency", None)
                    if isinstance(currency, str) and currency.strip():
                        out.attrs["currency"] = currency.strip().upper()
                except Exception:  # noqa: BLE001
                    pass
                return out
        last_err = RuntimeError("yfinance returned empty dataframe")
    except Exception as e:  # noqa: BLE001
        last_err = e

    # Mark bad briefly to avoid repeated hangs/timeouts.
    _YF_KNOWN_BAD_UNTIL = time.time() + max(60, _cache_ttl_seconds())
    if last_err:
        raise RuntimeError(f"yfinance failed for {ticker}: {last_err}") from last_err
    raise RuntimeError(f"yfinance returned no data for {ticker}")


_PERIOD_TO_RANGE: dict[str, str] = {
    "1d": "1d",
    "5d": "5d",
    "60d": "60d",
    "1mo": "1mo",
    "3mo": "3mo",
    "6mo": "6mo",
    "1y": "1y",
    "2y": "2y",
    "5y": "5y",
    "10y": "10y",
    "ytd": "ytd",
    "max": "max",
}


def _period_to_range(period: str) -> str:
    """Map a requested period to a Yahoo chart ``range`` value.

    Unknown periods keep the historical ``60d`` default so existing callers are
    unaffected. Long ranges are passed through because yearly/monthly/weekly
    aggregation needs multi-year daily history.
    """
    return _PERIOD_TO_RANGE.get(period.strip().lower(), "60d")


def _download_yahoo_chart(ticker: str, period: str, interval: str) -> pd.DataFrame:
    """Fallback: Yahoo Finance chart endpoint (public). Development-only."""
    range_ = _period_to_range(period)
    encoded_ticker = url_quote(ticker.strip().upper(), safe="")
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{encoded_ticker}"
    params = {"interval": interval, "range": range_}
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(url, params=params, headers=headers, timeout=10)
    if resp.status_code == 404:
        raise ValueError(f"Ticker '{ticker}' was not found on Yahoo Finance.")
    resp.raise_for_status()
    payload = resp.json()
    chart = payload.get("chart", {})
    if chart.get("error"):
        raise RuntimeError(f"Yahoo chart API error: {chart['error']}")
    result = (chart.get("result") or [None])[0]
    if not result:
        raise RuntimeError("Yahoo chart API returned no result")

    ts = result.get("timestamp") or []
    indicators = (result.get("indicators") or {}).get("quote") or []
    quote = indicators[0] if indicators else {}
    if not ts or not quote:
        raise RuntimeError("Yahoo chart API returned empty quote data")

    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(ts, unit="s", utc=True),
            "open": quote.get("open"),
            "high": quote.get("high"),
            "low": quote.get("low"),
            "close": quote.get("close"),
            "volume": quote.get("volume"),
        }
    )
    out = _normalize_df(df)
    if out.empty:
        raise RuntimeError("Yahoo chart API returned no usable rows")
    out.attrs["source"] = "yahoo_chart_api_fallback"
    out.attrs["source_note"] = (
        "yfinance failed in this environment; real OHLCV was fetched via Yahoo Finance chart API fallback "
        "(development-only)."
    )
    meta = result.get("meta") or {}
    currency = meta.get("currency") if isinstance(meta, dict) else None
    if isinstance(currency, str) and currency.strip():
        out.attrs["currency"] = currency.strip().upper()
    return out


def download_ohlcv(
    ticker: str = "AAPL",
    period: str = "60d",
    interval: str = "5m",
    *,
    allow_fallback: bool | None = None,
) -> pd.DataFrame:
    """Download OHLCV bars. Tries yfinance first, then Yahoo chart API fallback.

    Caches results in-process for PRICE_CACHE_TTL_SECONDS (default 300).
    Fallback is allowed only when APP_ENV=development.
    """
    ticker = ticker.upper().strip()
    policy = _data_source_policy()
    env = _env_name()
    ttl = _cache_ttl_seconds()
    cache_key = (ticker, period, interval)
    now = time.time()

    cached = _PRICE_CACHE.get(cache_key)
    if cached and (now - cached[0]) < ttl:
        df = cached[1].copy()
        df.attrs = dict(cached[1].attrs)
        df.attrs["cache"] = "hit"
        return df

    fallback_ok = _fallback_allowed() if allow_fallback is None else allow_fallback
    errors: list[str] = []

    if policy in {"auto", "yfinance"}:
        try:
            df = _download_yfinance(ticker, period, interval)
            _PRICE_CACHE[cache_key] = (time.time(), df.copy())
            return df
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            logger.warning("yfinance fetch failed for %s: %s", ticker, e)
            if policy == "yfinance":
                raise

    if policy in {"auto", "yahoo_chart"}:
        if not fallback_ok:
            msg = (
                f"Yahoo chart fallback is disabled when APP_ENV={env} (fallback allowed only in development). "
                f"yfinance error: {' | '.join(errors) if errors else 'not attempted'}"
            )
            raise ValueError(msg)
        df = _download_yahoo_chart(ticker, period, interval)
        _PRICE_CACHE[cache_key] = (time.time(), df.copy())
        return df

    raise ValueError(f"Unsupported DATA_SOURCE policy: {policy}")


def get_ingest_metadata(df: pd.DataFrame, ticker: str, period: str, interval: str) -> dict[str, Any]:
    """Return metadata describing the ingested dataset (no synthetic values)."""
    if df is None or df.empty or "timestamp" not in df.columns:
        return {
            "ticker": ticker.upper(),
            "period_requested": period,
            "interval": interval,
            "rows": 0,
            "start_utc": None,
            "end_utc": None,
            "span_days": None,
            "source": None,
        }
    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce").dropna()
    start = ts.min()
    end = ts.max()
    span_days = (end - start).total_seconds() / 86400.0 if pd.notna(start) and pd.notna(end) else None
    return {
        "ticker": ticker.upper(),
        "interval": interval,
        "rows": int(len(df)),
        "start_utc": start.isoformat() if pd.notna(start) else None,
        "end_utc": end.isoformat() if pd.notna(end) else None,
        "span_days": round(float(span_days), 6) if span_days is not None else None,
        "source": df.attrs.get("source"),
        "source_note": df.attrs.get("source_note"),
    }

