"""Genuine-news ingestion, classification and deduplication.

No headline is ever generated. Items come from configured RSS feeds (optional
licensed adapters can be added later), are classified by documented keyword
rules, deduplicated, and returned with source, link and publication time.
Without configured sources the feed is explicitly UNAVAILABLE.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree

import requests

POSITIVE = "positive"
NEGATIVE = "negative"
NEUTRAL = "neutral"

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

MARKET_US = "US"
MARKET_IN = "IN"
MARKET_GLOBAL = "GLOBAL"

POSITIVE_TERMS = (
    "beats", "surge", "rally", "upgrade", "growth", "profit", "record high",
    "gain", "bullish", "rate cut", "stimulus", "strong", "expansion", "buyback",
    "approval", "outperform", "rebound", "inflow",
)
NEGATIVE_TERMS = (
    "miss", "plunge", "fall", "downgrade", "loss", "recession", "bearish",
    "rate hike", "default", "fraud", "layoff", "weak", "contraction", "crash",
    "slump", "selloff", "outflow", "sanction", "war", "inflation",
)
HIGH_IMPACT_TERMS = (
    "federal reserve", "fed", "fomc", "rbi", "repo rate", "rate decision",
    "inflation", "cpi", "gdp", "jobs report", "nonfarm", "unemployment",
    "earnings", "budget", "tariff", "war", "election", "treasury yield", "vix",
    "monetary policy", "sebi", "nse", "bse",
)
MEDIUM_IMPACT_TERMS = (
    "oil", "crude", "rupee", "dollar", "bond", "yield", "merger", "acquisition",
    "ipo", "dividend", "guidance", "sector", "policy",
)
US_TERMS = (
    "fed", "federal reserve", "s&p", "nasdaq", "dow", "treasury", "vix",
    "wall street", "us market", "u.s.", "washington", "fomc",
)
IN_TERMS = (
    "nifty", "sensex", "bank nifty", "rbi", "nse", "bse", "india", "indian",
    "rupee", "sebi", "dalal street",
)


def _matches(text: str, terms: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for term in terms:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text):
            found.append(term)
    return found


def classify_news(title: str, summary: str = "") -> dict[str, Any]:
    """Classify sentiment, impact and market from the text itself."""
    text = f"{title or ''} {summary or ''}".lower()
    positive = _matches(text, POSITIVE_TERMS)
    negative = _matches(text, NEGATIVE_TERMS)
    if len(positive) > len(negative):
        sentiment = POSITIVE
    elif len(negative) > len(positive):
        sentiment = NEGATIVE
    else:
        sentiment = NEUTRAL
    high = _matches(text, HIGH_IMPACT_TERMS)
    medium = _matches(text, MEDIUM_IMPACT_TERMS)
    impact = HIGH if high else MEDIUM if medium else LOW
    if _matches(text, US_TERMS):
        market = MARKET_US
    elif _matches(text, IN_TERMS):
        market = MARKET_IN
    else:
        market = MARKET_GLOBAL
    return {
        "sentiment": sentiment,
        "impact": impact,
        "market": market,
        "matched_terms": {
            "positive": positive,
            "negative": negative,
            "high_impact": high,
            "medium_impact": medium,
        },
        "classification_method": "documented keyword rules; not an NLP probability",
    }


def _parse_datetime(value: str | None, fallback: datetime) -> datetime:
    if not value:
        return fallback
    text = value.strip()
    try:
        parsed = parsedate_to_datetime(text)
        if parsed is not None:
            return parsed.astimezone(UTC)
    except (TypeError, ValueError):
        pass
    try:
        normalized = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except ValueError:
        return fallback


def _item_id(url: str, headline: str) -> str:
    seed = (url or headline).strip().lower()
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def normalize_item(
    *,
    title: str,
    link: str = "",
    source: str = "unknown",
    published_at: str | None = None,
    summary: str = "",
    now: datetime | None = None,
) -> dict[str, Any] | None:
    headline = " ".join((title or "").split())
    if not headline:
        return None
    now = now or datetime.now(UTC)
    published = _parse_datetime(published_at, now)
    classification = classify_news(headline, summary)
    return {
        "id": _item_id(link, headline),
        "headline": headline,
        "summary": (summary or "").strip()[:400],
        "source": source,
        "url": link,
        "published_at": published.isoformat(),
        "is_breaking": bool(now - published <= timedelta(minutes=60)),
        "age_minutes": int(max(0, (now - published).total_seconds() // 60)),
        **classification,
    }


def dedupe_news(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the newest item per URL and per normalized headline."""
    seen_urls: set[str] = set()
    seen_headlines: set[str] = set()
    output: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda entry: entry.get("published_at") or "", reverse=True):
        url = (item.get("url") or "").strip().lower()
        headline = re.sub(r"[^a-z0-9]+", " ", (item.get("headline") or "").lower()).strip()
        if url and url in seen_urls:
            continue
        if headline and headline in seen_headlines:
            continue
        if url:
            seen_urls.add(url)
        if headline:
            seen_headlines.add(headline)
        output.append(item)
    return output


def parse_rss(xml_text: str, *, source: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML into normalized items (no invented entries)."""
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return []
    items: list[dict[str, Any]] = []
    for node in root.iter():
        tag = node.tag.split("}")[-1].lower()
        if tag not in {"item", "entry"}:
            continue
        values: dict[str, str] = {}
        link = ""
        for child in node:
            name = child.tag.split("}")[-1].lower()
            text = (child.text or "").strip()
            if name == "link":
                link = child.attrib.get("href", text)
            elif name in {"title", "description", "summary", "pubdate", "published", "updated"}:
                values[name] = text
        item = normalize_item(
            title=values.get("title", ""),
            link=link,
            source=source,
            published_at=(
                values.get("pubdate")
                or values.get("published")
                or values.get("updated")
            ),
            summary=values.get("description") or values.get("summary") or "",
            now=now,
        )
        if item is not None:
            items.append(item)
    return items


def configured_feeds() -> list[str]:
    raw = os.environ.get("NEWS_RSS_URLS", "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def fetch_news(
    feeds: list[str] | None = None,
    *,
    timeout: float = 10.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch configured feeds; never returns invented headlines."""
    now = now or datetime.now(UTC)
    urls = configured_feeds() if feeds is None else feeds
    if not urls:
        return {
            "status": "UNAVAILABLE",
            "items": [],
            "sources": [],
            "fetched_at": now.isoformat(),
            "errors": [],
            "reason": (
                "No news sources are configured. Set NEWS_RSS_URLS to official or "
                "licensed RSS feeds; no headline is generated locally."
            ),
        }
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    sources: list[str] = []
    for url in urls:
        try:
            response = requests.get(
                url,
                timeout=timeout,
                headers={"User-Agent": "stock-predictor/0.1 (+personal research)"},
            )
            response.raise_for_status()
            source = url.split("//")[-1].split("/")[0]
            sources.append(source)
            items.extend(parse_rss(response.text, source=source, now=now))
        except Exception as exc:  # noqa: BLE001 - reported, never replaced with fake news
            errors.append(f"{url}: {type(exc).__name__}")
    deduped = dedupe_news(items)
    return {
        "status": "OK" if deduped and not errors else "PARTIAL" if deduped else "UNAVAILABLE",
        "items": deduped[:100],
        "sources": sources,
        "fetched_at": now.isoformat(),
        "errors": errors,
        "counts": {
            "positive": sum(1 for item in deduped if item["sentiment"] == POSITIVE),
            "negative": sum(1 for item in deduped if item["sentiment"] == NEGATIVE),
            "neutral": sum(1 for item in deduped if item["sentiment"] == NEUTRAL),
            "high_impact": sum(1 for item in deduped if item["impact"] == HIGH),
        },
        "note": (
            "Headlines are shown as published by their source. Classification is "
            "keyword-based and is not a guarantee of market direction."
        ),
    }
