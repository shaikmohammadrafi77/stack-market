"""Paper trading with hard risk gates and an append-only journal.

There is deliberately no broker integration: every fill is simulated and the
module cannot place a real order. All limits are enforced server-side and a
rejected order returns the exact rule that failed.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.services.analysis.market_data import market_status
from app.services.db_models import PaperAccount, PaperEvent, PaperTrade

DEFAULT_CAPITAL = 100_000.0
DEFAULT_ACCOUNT = "default"


class RiskRejection(ValueError):
    """Raised when a paper order violates a configured risk rule."""

    def __init__(self, rule: str, detail: str):
        super().__init__(detail)
        self.rule = rule
        self.detail = detail


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _num(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RiskRejection("invalid_price", f"{name} must be a number.") from exc
    if not math.isfinite(number) or number <= 0:
        raise RiskRejection("invalid_price", f"{name} must be a positive number.")
    return number


def get_or_create_account(
    db: Session,
    *,
    name: str = DEFAULT_ACCOUNT,
    initial_capital: float | None = None,
) -> PaperAccount:
    account = db.query(PaperAccount).filter(PaperAccount.name == name).one_or_none()
    if account is not None:
        return account
    capital = float(initial_capital or DEFAULT_CAPITAL)
    account = PaperAccount(
        name=name,
        initial_capital=capital,
        cash=capital,
        peak_equity=capital,
        start_of_day_equity=capital,
        start_of_day_date=_now().date().isoformat(),
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def reset_account(
    db: Session,
    *,
    name: str = DEFAULT_ACCOUNT,
    initial_capital: float | None = None,
    risk_per_trade_pct: float | None = None,
    max_daily_loss_pct: float | None = None,
    max_open_positions: int | None = None,
    max_drawdown_pct: float | None = None,
    min_risk_reward: float | None = None,
    enforce_session: bool | None = None,
) -> PaperAccount:
    """Reset the account and delete its trades (paper data only)."""
    account = get_or_create_account(db, name=name)
    capital = float(initial_capital or account.initial_capital or DEFAULT_CAPITAL)
    db.query(PaperTrade).filter(PaperTrade.account_id == account.id).delete()
    db.query(PaperEvent).filter(PaperEvent.account_id == account.id).delete()
    account.initial_capital = capital
    account.cash = capital
    account.peak_equity = capital
    account.start_of_day_equity = capital
    account.start_of_day_date = _now().date().isoformat()
    account.cooldown_until = None
    if risk_per_trade_pct is not None:
        account.risk_per_trade_pct = float(risk_per_trade_pct)
    if max_daily_loss_pct is not None:
        account.max_daily_loss_pct = float(max_daily_loss_pct)
    if max_open_positions is not None:
        account.max_open_positions = int(max_open_positions)
    if max_drawdown_pct is not None:
        account.max_drawdown_pct = float(max_drawdown_pct)
    if min_risk_reward is not None:
        account.min_risk_reward = float(min_risk_reward)
    if enforce_session is not None:
        account.enforce_session = 1 if enforce_session else 0
    db.commit()
    db.refresh(account)
    return account


def _open_trades(db: Session, account: PaperAccount) -> list[PaperTrade]:
    return (
        db.query(PaperTrade)
        .filter(PaperTrade.account_id == account.id, PaperTrade.status == "open")
        .order_by(PaperTrade.opened_at.asc())
        .all()
    )


def _closed_trades(db: Session, account: PaperAccount) -> list[PaperTrade]:
    return (
        db.query(PaperTrade)
        .filter(PaperTrade.account_id == account.id, PaperTrade.status == "closed")
        .order_by(PaperTrade.closed_at.asc())
        .all()
    )


def _equity(account: PaperAccount, open_trades: list[PaperTrade]) -> float:
    return float(account.cash) + sum(
        float(trade.entry_price) * int(trade.quantity) for trade in open_trades
    )


def _roll_day(db: Session, account: PaperAccount, now: datetime) -> None:
    today = now.date().isoformat()
    if account.start_of_day_date != today:
        open_trades = _open_trades(db, account)
        account.start_of_day_date = today
        account.start_of_day_equity = _equity(account, open_trades)


def _realized_today(db: Session, account: PaperAccount, now: datetime) -> float:
    today = now.date()
    total = 0.0
    for trade in _closed_trades(db, account):
        closed_at = _as_utc(trade.closed_at)
        if closed_at is not None and closed_at.date() == today and trade.pnl is not None:
            total += float(trade.pnl)
    return total


def _trailing_losses(db: Session, account: PaperAccount) -> int:
    count = 0
    for trade in reversed(_closed_trades(db, account)):
        if trade.pnl is not None and float(trade.pnl) < 0:
            count += 1
        else:
            break
    return count


def _journal(
    db: Session,
    account: PaperAccount,
    event_type: str,
    message: str,
    *,
    trade_id: int | None = None,
    rule: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        PaperEvent(
            account_id=account.id,
            trade_id=trade_id,
            event_type=event_type,
            message=message,
            rule=rule,
            payload=None if payload is None else json.dumps(payload, default=str),
        )
    )


def trade_to_dict(trade: PaperTrade) -> dict[str, Any]:
    return {
        "id": trade.id,
        "ticker": trade.ticker,
        "side": trade.side,
        "quantity": trade.quantity,
        "entry_price": trade.entry_price,
        "stop_loss": trade.stop_loss,
        "target_1": trade.target_1,
        "target_2": trade.target_2,
        "risk_reward": trade.risk_reward,
        "setup_type": trade.setup_type,
        "confluence_score": trade.confluence_score,
        "status": trade.status,
        "exit_price": trade.exit_price,
        "exit_reason": trade.exit_reason,
        "pnl": trade.pnl,
        "pnl_pct": trade.pnl_pct,
        "notes": trade.notes,
        "opened_at": _as_utc(trade.opened_at),
        "closed_at": _as_utc(trade.closed_at),
    }


def account_state(
    db: Session, account: PaperAccount, *, now: datetime | None = None
) -> dict[str, Any]:
    now = now or _now()
    _roll_day(db, account, now)
    open_trades = _open_trades(db, account)
    equity = _equity(account, open_trades)
    realized_today = _realized_today(db, account, now)
    daily_loss_pct = (
        max(0.0, (float(account.start_of_day_equity) - (float(account.start_of_day_equity) + realized_today)))
        / float(account.start_of_day_equity)
        * 100.0
        if account.start_of_day_equity
        else 0.0
    )
    peak = max(float(account.peak_equity or 0.0), equity)
    drawdown_pct = ((peak - equity) / peak * 100.0) if peak > 0 else 0.0
    cooldown_until = _as_utc(account.cooldown_until)
    in_cooldown = bool(cooldown_until and cooldown_until > now)

    blocked: list[str] = []
    if daily_loss_pct >= float(account.max_daily_loss_pct):
        blocked.append("daily_loss_limit")
    if drawdown_pct >= float(account.max_drawdown_pct):
        blocked.append("drawdown_limit")
    if len(open_trades) >= int(account.max_open_positions):
        blocked.append("max_open_positions")
    if in_cooldown:
        blocked.append("cooldown")

    return {
        "id": account.id,
        "name": account.name,
        "mode": "paper",
        "initial_capital": round(float(account.initial_capital), 2),
        "cash": round(float(account.cash), 2),
        "equity": round(equity, 2),
        "open_positions": len(open_trades),
        "realized_pnl_today": round(realized_today, 2),
        "daily_loss_pct": round(daily_loss_pct, 4),
        "drawdown_pct": round(drawdown_pct, 4),
        "peak_equity": round(peak, 2),
        "cooldown_until": cooldown_until,
        "risk": {
            "risk_per_trade_pct": float(account.risk_per_trade_pct),
            "max_daily_loss_pct": float(account.max_daily_loss_pct),
            "max_open_positions": int(account.max_open_positions),
            "max_drawdown_pct": float(account.max_drawdown_pct),
            "min_risk_reward": float(account.min_risk_reward),
            "cooldown_minutes": int(account.cooldown_minutes),
            "enforce_session": bool(account.enforce_session),
            "session_hours_ist": "09:15-15:30",
        },
        "risk_status": {
            "trading_allowed": not blocked,
            "blocked_reasons": blocked,
        },
        "real_money": False,
    }


def _reject(
    db: Session, account: PaperAccount, rule: str, detail: str, payload: dict[str, Any] | None = None
) -> None:
    _journal(db, account, "risk_rejection", detail, rule=rule, payload=payload)
    db.commit()
    raise RiskRejection(rule, detail)


def place_order(
    db: Session,
    account: PaperAccount,
    *,
    ticker: str,
    side: str,
    entry_price: float,
    stop_loss: float,
    target_1: float,
    target_2: float | None = None,
    quantity: int | None = None,
    setup_type: str | None = None,
    confluence_score: int | None = None,
    notes: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or _now()
    _roll_day(db, account, now)
    normalized_ticker = (ticker or "").strip().upper()
    normalized_side = (side or "").strip().lower()
    if normalized_side in {"buy", "long"}:
        normalized_side = "long"
    elif normalized_side in {"sell", "short"}:
        normalized_side = "short"
    else:
        _reject(db, account, "invalid_side", "Side must be BUY/long or SELL/short.")

    if account.enforce_session and not market_status(now)["market_open"]:
        _reject(
            db,
            account,
            "session_closed",
            "New paper entries are restricted to the NSE session (09:15-15:30 IST, Mon-Fri).",
        )

    entry = _num(entry_price, "entry_price")
    stop = _num(stop_loss, "stop_loss")
    target = _num(target_1, "target_1")

    if normalized_side == "long":
        if stop >= entry:
            _reject(db, account, "invalid_stop", "Long stop-loss must be below the entry price.")
        if target <= entry:
            _reject(db, account, "invalid_target", "Long target must be above the entry price.")
    else:
        if stop <= entry:
            _reject(db, account, "invalid_stop", "Short stop-loss must be above the entry price.")
        if target >= entry:
            _reject(db, account, "invalid_target", "Short target must be below the entry price.")

    risk_per_share = abs(entry - stop)
    reward_per_share = abs(target - entry)
    rr = reward_per_share / risk_per_share if risk_per_share > 0 else 0.0
    if rr < float(account.min_risk_reward):
        _reject(
            db,
            account,
            "min_risk_reward",
            f"Risk/reward {rr:.2f} is below the configured minimum {account.min_risk_reward:.2f}.",
        )

    open_trades = _open_trades(db, account)
    if any(trade.ticker == normalized_ticker for trade in open_trades):
        _reject(
            db,
            account,
            "position_already_open",
            f"A paper position for {normalized_ticker} is already open (no averaging down).",
        )

    if len(open_trades) >= int(account.max_open_positions):
        _reject(
            db,
            account,
            "max_open_positions",
            f"Maximum of {account.max_open_positions} open positions reached.",
        )

    cooldown_until = _as_utc(account.cooldown_until)
    if cooldown_until and cooldown_until > now:
        _reject(
            db,
            account,
            "cooldown",
            f"Account is in a consecutive-loss cooldown until {cooldown_until.isoformat()}.",
        )

    realized_today = _realized_today(db, account, now)
    daily_loss_pct = (
        max(0.0, -realized_today) / float(account.start_of_day_equity) * 100.0
        if account.start_of_day_equity
        else 0.0
    )
    if daily_loss_pct >= float(account.max_daily_loss_pct):
        _reject(
            db,
            account,
            "daily_loss_limit",
            f"Daily loss {daily_loss_pct:.2f}% reached the {account.max_daily_loss_pct:.2f}% limit.",
        )

    equity = _equity(account, open_trades)
    peak = max(float(account.peak_equity or 0.0), equity)
    drawdown_pct = ((peak - equity) / peak * 100.0) if peak > 0 else 0.0
    if drawdown_pct >= float(account.max_drawdown_pct):
        _reject(
            db,
            account,
            "drawdown_limit",
            f"Drawdown {drawdown_pct:.2f}% reached the {account.max_drawdown_pct:.2f}% limit.",
        )

    risk_amount = equity * float(account.risk_per_trade_pct) / 100.0
    if quantity is None:
        sized = int(math.floor(risk_amount / risk_per_share)) if risk_per_share > 0 else 0
        if sized < 1:
            _reject(
                db,
                account,
                "position_too_small",
                "Risk budget is smaller than one share at the requested stop distance.",
            )
        quantity = sized
    else:
        if int(quantity) < 1:
            _reject(db, account, "invalid_quantity", "Quantity must be at least 1.")

    cost = entry * int(quantity)
    if cost > float(account.cash):
        _reject(
            db,
            account,
            "insufficient_cash",
            f"Position cost {cost:.2f} exceeds available cash {account.cash:.2f}.",
        )

    trade = PaperTrade(
        account_id=account.id,
        ticker=normalized_ticker,
        side=normalized_side,
        quantity=int(quantity),
        entry_price=round(entry, 4),
        stop_loss=round(stop, 4),
        target_1=round(target, 4),
        target_2=None if target_2 is None else round(_num(target_2, "target_2"), 4),
        risk_reward=round(rr, 4),
        setup_type=setup_type,
        confluence_score=confluence_score,
        status="open",
        notes=notes,
        opened_at=now,
    )
    account.cash = float(account.cash) - cost
    db.add(trade)
    db.flush()
    _journal(
        db,
        account,
        "opened",
        f"Opened {normalized_side} {quantity} {normalized_ticker} at {entry:.2f} "
        f"(stop {stop:.2f}, target {target:.2f}, RR {rr:.2f}).",
        trade_id=trade.id,
        payload={
            "entry": entry,
            "stop": stop,
            "target_1": target,
            "risk_reward": rr,
            "setup_type": setup_type,
        },
    )
    db.commit()
    db.refresh(trade)
    db.refresh(account)
    return {
        "trade": trade_to_dict(trade),
        "account": account_state(db, account, now=now),
        "real_money": False,
        "note": "Simulated paper fill. No broker order was placed.",
    }


def close_trade(
    db: Session,
    account: PaperAccount,
    trade_id: int,
    *,
    price: float | None = None,
    reason: str = "manual",
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or _now()
    trade = (
        db.query(PaperTrade)
        .filter(PaperTrade.id == trade_id, PaperTrade.account_id == account.id)
        .one_or_none()
    )
    if trade is None:
        raise RiskRejection("trade_not_found", f"Paper trade {trade_id} was not found.")
    if trade.status != "open":
        raise RiskRejection("trade_closed", f"Paper trade {trade_id} is already closed.")

    exit_price = _num(price if price is not None else trade.entry_price, "exit_price")
    if trade.side == "long":
        pnl = (exit_price - float(trade.entry_price)) * int(trade.quantity)
        pnl_pct = (exit_price / float(trade.entry_price) - 1.0) * 100.0
    else:
        pnl = (float(trade.entry_price) - exit_price) * int(trade.quantity)
        pnl_pct = (1.0 - exit_price / float(trade.entry_price)) * 100.0

    trade.status = "closed"
    trade.exit_price = round(exit_price, 4)
    trade.exit_reason = reason
    trade.pnl = round(float(pnl), 2)
    trade.pnl_pct = round(float(pnl_pct), 4)
    trade.closed_at = now

    account.cash = float(account.cash) + float(exit_price) * int(trade.quantity)
    if pnl < 0 and _trailing_losses_after(db, account, trade) >= 2:
        account.cooldown_until = now + timedelta(minutes=int(account.cooldown_minutes))

    _journal(
        db,
        account,
        "closed",
        f"Closed {trade.side} {trade.ticker} at {exit_price:.2f} ({reason}); PnL {pnl:.2f}.",
        trade_id=trade.id,
        payload={"exit_price": exit_price, "pnl": pnl, "pnl_pct": pnl_pct, "reason": reason},
    )
    db.commit()
    db.refresh(trade)
    db.refresh(account)

    closed = _closed_trades(db, account)
    equity = _equity(account, _open_trades(db, account))
    account.peak_equity = max(float(account.peak_equity or 0.0), equity)
    db.commit()
    return {
        "trade": trade_to_dict(trade),
        "account": account_state(db, account, now=now),
        "performance": performance(db, account, closed=closed),
        "real_money": False,
    }


def _trailing_losses_after(db: Session, account: PaperAccount, trade: PaperTrade) -> int:
    """Trailing losses including ``trade`` (already mutated but not committed)."""
    count = 0
    if trade.pnl is not None and float(trade.pnl) < 0:
        count = 1
    for previous in reversed(_closed_trades(db, account)):
        if previous.id == trade.id:
            continue
        if previous.pnl is not None and float(previous.pnl) < 0:
            count += 1
        else:
            break
    return count


def mark_trade(
    db: Session,
    account: PaperAccount,
    trade_id: int,
    *,
    price: float,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Mark to market; close automatically on stop or target breach."""
    now = now or _now()
    trade = (
        db.query(PaperTrade)
        .filter(PaperTrade.id == trade_id, PaperTrade.account_id == account.id)
        .one_or_none()
    )
    if trade is None:
        raise RiskRejection("trade_not_found", f"Paper trade {trade_id} was not found.")
    if trade.status != "open":
        return {"trade": trade_to_dict(trade), "closed": True, "event": "already_closed"}

    last = _num(price, "price")
    unrealized = (
        (last - float(trade.entry_price)) * int(trade.quantity)
        if trade.side == "long"
        else (float(trade.entry_price) - last) * int(trade.quantity)
    )

    if trade.side == "long":
        if last <= float(trade.stop_loss):
            return {
                **close_trade(db, account, trade.id, price=last, reason="stop_loss", now=now),
                "event": "stop_loss",
                "closed": True,
            }
        if last >= float(trade.target_1):
            return {
                **close_trade(db, account, trade.id, price=last, reason="target_1", now=now),
                "event": "target_1",
                "closed": True,
            }
    else:
        if last >= float(trade.stop_loss):
            return {
                **close_trade(db, account, trade.id, price=last, reason="stop_loss", now=now),
                "event": "stop_loss",
                "closed": True,
            }
        if last <= float(trade.target_1):
            return {
                **close_trade(db, account, trade.id, price=last, reason="target_1", now=now),
                "event": "target_1",
                "closed": True,
            }

    _journal(
        db,
        account,
        "marked",
        f"Marked {trade.ticker} at {last:.2f}; unrealized PnL {unrealized:.2f}.",
        trade_id=trade.id,
        payload={"price": last, "unrealized_pnl": unrealized},
    )
    db.commit()
    return {
        "trade": trade_to_dict(trade),
        "closed": False,
        "event": "marked",
        "unrealized_pnl": round(float(unrealized), 2),
        "account": account_state(db, account, now=now),
    }


def list_trades(
    db: Session, account: PaperAccount, *, status: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    query = db.query(PaperTrade).filter(PaperTrade.account_id == account.id)
    if status:
        query = query.filter(PaperTrade.status == status)
    trades = query.order_by(desc(PaperTrade.opened_at)).limit(max(1, min(limit, 500))).all()
    return [trade_to_dict(trade) for trade in trades]


def journal_entries(db: Session, account: PaperAccount, *, limit: int = 50) -> list[dict[str, Any]]:
    events = (
        db.query(PaperEvent)
        .filter(PaperEvent.account_id == account.id)
        .order_by(desc(PaperEvent.created_at))
        .limit(max(1, min(limit, 500)))
        .all()
    )
    return [
        {
            "id": event.id,
            "event_type": event.event_type,
            "message": event.message,
            "rule": event.rule,
            "trade_id": event.trade_id,
            "created_at": _as_utc(event.created_at),
        }
        for event in events
    ]


def performance(
    db: Session, account: PaperAccount, *, closed: list[PaperTrade] | None = None
) -> dict[str, Any]:
    trades = closed if closed is not None else _closed_trades(db, account)
    pnls = [float(trade.pnl) for trade in trades if trade.pnl is not None]
    returns = [
        float(trade.pnl_pct) / 100.0 for trade in trades if trade.pnl_pct is not None
    ]
    if not pnls:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "profit_factor": None,
            "expectancy": None,
            "avg_win": None,
            "avg_loss": None,
            "total_pnl": 0.0,
            "total_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe_trade_level": None,
            "sortino_trade_level": None,
            "avg_risk_reward": None,
            "note": "No closed paper trades yet.",
        }

    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    equity = float(account.initial_capital)
    peak = equity
    max_dd = 0.0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak * 100.0)

    mean_return = sum(returns) / len(returns) if returns else 0.0
    std_return = (
        math.sqrt(sum((value - mean_return) ** 2 for value in returns) / (len(returns) - 1))
        if len(returns) > 1
        else 0.0
    )
    downside = [value for value in returns if value < 0]
    downside_std = (
        math.sqrt(sum(value**2 for value in downside) / len(downside)) if downside else 0.0
    )
    rr_values = [float(trade.risk_reward) for trade in trades]

    return {
        "trades": len(pnls),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(pnls) * 100.0, 4),
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss > 0 else None,
        "expectancy": round(sum(pnls) / len(pnls), 4),
        "avg_win": round(sum(wins) / len(wins), 4) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 4) if losses else None,
        "total_pnl": round(sum(pnls), 2),
        "total_return_pct": round(
            sum(pnls) / float(account.initial_capital) * 100.0, 4
        )
        if account.initial_capital
        else None,
        "max_drawdown_pct": round(max_dd, 4),
        "sharpe_trade_level": round(mean_return / std_return, 4) if std_return > 0 else None,
        "sortino_trade_level": round(mean_return / downside_std, 4) if downside_std > 0 else None,
        "avg_risk_reward": round(sum(rr_values) / len(rr_values), 4) if rr_values else None,
        "note": (
            "Computed from simulated closed trades. Trade-level Sharpe/Sortino are not "
            "annualized and are not evidence of future performance."
        ),
    }
