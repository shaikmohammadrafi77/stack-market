"""Persistent AI alerts with deduplication and final outcomes.

Every generated alert is stored once per dedupe key. Terminal outcomes are
never reopened, and a repeated evaluation cannot create a duplicate row.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.db_models import AgentAlert

TERMINAL_OUTCOMES = {"stop_loss_hit", "target_2_hit", "invalidated", "expired", "no_trade"}
OUTCOME_STATUS = {
    "entry_triggered": "triggered",
    "target_1_hit": "triggered",
    "stop_loss_hit": "invalidated",
    "target_2_hit": "completed",
    "invalidated": "invalidated",
    "expired": "expired",
    "no_trade": "no_trade",
}
ALERT_STATUS = {
    "NO TRADE": ("no_trade", "no_trade", "info"),
    "STOP-LOSS HIT": ("invalidated", "stop_loss_hit", "critical"),
    "TARGET 1 HIT": ("triggered", "target_1_hit", "success"),
    "TARGET 2 HIT": ("completed", "target_2_hit", "success"),
    "SETUP INVALIDATED": ("invalidated", "invalidated", "critical"),
    "POSSIBLE BULL TRAP": ("active", None, "warning"),
    "POSSIBLE BEAR TRAP": ("active", None, "warning"),
    "BREAKOUT ALERT": ("active", None, "warning"),
    "BREAKDOWN ALERT": ("active", None, "warning"),
    "ENTRY CONDITION CONFIRMED": ("active", None, "success"),
    "BUY WATCH": ("active", None, "info"),
    "SELL WATCH": ("active", None, "info"),
}


def _now() -> datetime:
    return datetime.now(UTC)


def serialize(alert: AgentAlert) -> dict[str, Any]:
    payload = json.loads(alert.payload) if alert.payload else None
    return {
        "id": alert.id,
        "ticker": alert.ticker,
        "alert_type": alert.alert_type,
        "timeframe": alert.timeframe,
        "direction": alert.direction,
        "status": alert.status,
        "severity": alert.severity,
        "price": alert.price,
        "entry": alert.entry,
        "stop_loss": alert.stop_loss,
        "target_1": alert.target_1,
        "target_2": alert.target_2,
        "risk_reward": alert.risk_reward,
        "quantity": alert.quantity,
        "max_loss": alert.max_loss,
        "reason": alert.reason,
        "dedupe_key": alert.dedupe_key,
        "outcome": alert.outcome,
        "outcome_price": alert.outcome_price,
        "created_at": alert.created_at.isoformat() if alert.created_at else None,
        "updated_at": alert.updated_at.isoformat() if alert.updated_at else None,
        "outcome_at": alert.outcome_at.isoformat() if alert.outcome_at else None,
        "payload": payload,
    }


def _dedupe_key(ticker: str, alert: dict[str, Any]) -> str:
    """Stable key that also separates distinct events sharing a base key.

    Trap alerts can have the same type/timeframe/direction/levels. A short
    fingerprint of the reason and involved level keeps repeated evaluations of
    the *same* event deduplicated while distinct events get distinct rows.
    """
    existing = alert.get("dedupe_key")
    if existing:
        base = str(existing)
    else:
        base = "|".join(
            str(part)
            for part in (
                ticker,
                alert.get("alert_type"),
                alert.get("timeframe"),
                alert.get("direction"),
                alert.get("entry"),
                alert.get("stop_loss"),
            )
        )
    fingerprint = hashlib.sha1(
        f"{base}|{alert.get('price_level')}|{alert.get('reason')}".encode("utf-8")
    ).hexdigest()[:10]
    return f"{base}|{fingerprint}"


def sync_alerts(
    db: Session, *, ticker: str, alerts: list[dict[str, Any]]
) -> dict[str, Any]:
    """Create new alerts once; update status only while not terminal."""
    created = 0
    updated = 0
    unchanged = 0
    for candidate in alerts:
        alert_type = str(candidate.get("alert_type") or "").strip()
        if not alert_type:
            continue
        key = _dedupe_key(ticker, candidate)
        status, outcome, severity = ALERT_STATUS.get(
            alert_type, ("active", None, candidate.get("severity") or "info")
        )
        existing = db.query(AgentAlert).filter(AgentAlert.dedupe_key == key).one_or_none()
        if existing is not None:
            if existing.outcome in TERMINAL_OUTCOMES or existing.status in {
                "invalidated",
                "completed",
                "expired",
                "no_trade",
            }:
                unchanged += 1
                continue
            if outcome and existing.outcome != outcome:
                existing.outcome = outcome
                existing.status = status
                existing.outcome_at = _now()
                updated += 1
            else:
                unchanged += 1
            continue
        payload = {
            key_name: candidate.get(key_name)
            for key_name in (
                "higher_timeframe_evidence",
                "intraday_evidence",
                "execution_evidence",
                "invalidation",
                "position_sizing",
                "invalidation_conditions",
            )
            if candidate.get(key_name) is not None
        }
        try:
            # A savepoint keeps one duplicate insert from poisoning the whole
            # request (and turning a successful analysis into a 502).
            with db.begin_nested():
                db.add(
                    AgentAlert(
                        ticker=ticker,
                        alert_type=alert_type,
                        timeframe=str(candidate.get("timeframe") or "1m"),
                        direction=candidate.get("direction"),
                        status=status,
                        severity=severity,
                        price=candidate.get("price"),
                        entry=candidate.get("entry"),
                        stop_loss=candidate.get("stop_loss"),
                        target_1=candidate.get("target_1"),
                        target_2=candidate.get("target_2"),
                        risk_reward=candidate.get("risk_reward"),
                        quantity=(candidate.get("position_sizing") or {}).get("quantity"),
                        max_loss=candidate.get("estimated_max_loss"),
                        reason=str(candidate.get("reason") or alert_type),
                        dedupe_key=key,
                        payload=json.dumps(payload, default=str) if payload else None,
                        outcome=outcome,
                        outcome_at=_now() if outcome else None,
                    )
                )
                db.flush()
        except IntegrityError:
            unchanged += 1
            continue
        created += 1
    db.commit()
    items = list_alerts(db, ticker=ticker, limit=50)
    return {
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "items": items,
        "note": "Repeated evaluations never create duplicate alerts.",
    }


def list_alerts(
    db: Session, *, ticker: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    query = db.query(AgentAlert)
    if ticker:
        query = query.filter(AgentAlert.ticker == ticker.upper())
    rows = query.order_by(AgentAlert.created_at.desc(), AgentAlert.id.desc()).limit(
        max(1, min(limit, 200))
    )
    return [serialize(row) for row in rows]


def record_outcome(
    db: Session, *, alert_id: int, outcome: str, price: float | None = None
) -> dict[str, Any]:
    if outcome not in OUTCOME_STATUS:
        raise ValueError(
            "Unknown outcome. Use one of: " + ", ".join(sorted(OUTCOME_STATUS)) + "."
        )
    alert = db.query(AgentAlert).filter(AgentAlert.id == alert_id).one_or_none()
    if alert is None:
        raise ValueError(f"Alert {alert_id} was not found.")
    if alert.outcome in TERMINAL_OUTCOMES:
        if alert.outcome == outcome:
            return {**serialize(alert), "note": "Outcome already recorded; unchanged."}
        raise ValueError(
            f"Alert {alert_id} already has terminal outcome '{alert.outcome}'; it cannot be reopened."
        )
    alert.outcome = outcome
    alert.status = OUTCOME_STATUS[outcome]
    alert.outcome_price = price
    alert.outcome_at = _now()
    db.commit()
    db.refresh(alert)
    return serialize(alert)
