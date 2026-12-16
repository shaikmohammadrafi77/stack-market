"""Paper trading and risk-gate tests (in-memory SQLite, no network)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.services.analysis import paper
from app.services.analysis.paper import RiskRejection

NOW = datetime(2026, 1, 5, 6, 0, tzinfo=UTC)  # Monday 11:30 IST


def _account(db):
    return paper.reset_account(
        db,
        initial_capital=1_000_000.0,
        risk_per_trade_pct=1.0,
        enforce_session=False,
    )


def _order(account, db, **overrides):
    payload = {
        "ticker": "RELIANCE.NS",
        "side": "BUY",
        "entry_price": 100.0,
        "stop_loss": 95.0,
        "target_1": 107.5,
        "target_2": 112.5,
        "now": NOW,
    }
    payload.update(overrides)
    return paper.place_order(db, account, **payload)


def test_default_account_is_created_once(test_db_session) -> None:
    first = paper.get_or_create_account(test_db_session)
    second = paper.get_or_create_account(test_db_session)
    assert first.id == second.id
    assert first.initial_capital == pytest.approx(100_000.0)
    assert first.cash == pytest.approx(100_000.0)


def test_position_sizing_uses_risk_budget(test_db_session) -> None:
    account = _account(test_db_session)
    result = _order(account, test_db_session)
    trade = result["trade"]
    assert trade["quantity"] == 2000  # 10,000 risk / 5 per share
    assert result["account"]["open_positions"] == 1
    assert result["real_money"] is False
    assert account.cash == pytest.approx(1_000_000 - 100 * 2000)


def test_missing_stop_side_is_rejected(test_db_session) -> None:
    account = _account(test_db_session)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, stop_loss=101.0)
    assert exc.value.rule == "invalid_stop"


def test_low_risk_reward_is_rejected(test_db_session) -> None:
    account = _account(test_db_session)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, target_1=103.0)
    assert exc.value.rule == "min_risk_reward"
    assert paper.list_trades(test_db_session, account) == []


def test_duplicate_ticker_is_rejected(test_db_session) -> None:
    account = _account(test_db_session)
    _order(account, test_db_session)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, entry_price=101.0, stop_loss=96.0, target_1=108.5)
    assert exc.value.rule == "position_already_open"


def test_max_open_positions_is_enforced(test_db_session) -> None:
    account = paper.reset_account(test_db_session, max_open_positions=1, enforce_session=False)
    _order(account, test_db_session)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, ticker="TCS.NS")
    assert exc.value.rule == "max_open_positions"


def test_close_trade_realises_pnl_and_metrics(test_db_session) -> None:
    account = _account(test_db_session)
    opened = _order(account, test_db_session, quantity=100)
    trade_id = opened["trade"]["id"]
    closed = paper.close_trade(test_db_session, account, trade_id, price=110.0, reason="target_1", now=NOW)
    assert closed["trade"]["status"] == "closed"
    assert closed["trade"]["pnl"] == pytest.approx(1000.0)
    assert closed["performance"]["trades"] == 1
    assert closed["performance"]["win_rate"] == pytest.approx(100.0)
    assert closed["performance"]["total_pnl"] == pytest.approx(1000.0)
    assert closed["account"]["open_positions"] == 0


def test_mark_to_market_closes_at_stop(test_db_session) -> None:
    account = _account(test_db_session)
    opened = _order(account, test_db_session, quantity=100)
    marked = paper.mark_trade(
        test_db_session, account, opened["trade"]["id"], price=94.0, now=NOW
    )
    assert marked["closed"] is True
    assert marked["event"] == "stop_loss"
    assert marked["trade"]["exit_reason"] == "stop_loss"
    assert marked["trade"]["pnl"] < 0


def test_mark_to_market_keeps_position_open_inside_range(test_db_session) -> None:
    account = _account(test_db_session)
    opened = _order(account, test_db_session, quantity=100)
    marked = paper.mark_trade(
        test_db_session, account, opened["trade"]["id"], price=101.0, now=NOW
    )
    assert marked["closed"] is False
    assert marked["unrealized_pnl"] == pytest.approx(100.0)


def test_cooldown_after_two_consecutive_losses(test_db_session) -> None:
    account = _account(test_db_session)
    first = _order(account, test_db_session, ticker="RELIANCE.NS", quantity=100)
    second = _order(account, test_db_session, ticker="TCS.NS", quantity=100)
    paper.close_trade(test_db_session, account, first["trade"]["id"], price=90.0, now=NOW)
    paper.close_trade(test_db_session, account, second["trade"]["id"], price=90.0, now=NOW)
    test_db_session.refresh(account)
    assert account.cooldown_until is not None

    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, ticker="INFY.NS", quantity=10)
    assert exc.value.rule == "cooldown"


def test_daily_loss_limit_blocks_new_entries(test_db_session) -> None:
    account = paper.reset_account(
        test_db_session, max_daily_loss_pct=0.5, enforce_session=False
    )
    opened = _order(account, test_db_session, quantity=100)
    paper.close_trade(test_db_session, account, opened["trade"]["id"], price=90.0, now=NOW)
    test_db_session.refresh(account)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, ticker="TCS.NS", quantity=10)
    assert exc.value.rule == "daily_loss_limit"


def test_session_restriction_blocks_weekend_entries(test_db_session) -> None:
    account = paper.reset_account(test_db_session, enforce_session=True)
    sunday = datetime(2026, 1, 4, 12, 0, tzinfo=UTC)  # Sunday 17:30 IST
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, now=sunday)
    assert exc.value.rule == "session_closed"


def test_insufficient_cash_is_rejected(test_db_session) -> None:
    account = paper.reset_account(test_db_session, initial_capital=10_000.0, enforce_session=False)
    with pytest.raises(RiskRejection) as exc:
        _order(account, test_db_session, quantity=500)
    assert exc.value.rule == "insufficient_cash"


def test_reset_clears_trades_and_events(test_db_session) -> None:
    account = _account(test_db_session)
    _order(account, test_db_session)
    paper.reset_account(test_db_session, initial_capital=500_000.0, enforce_session=False)
    assert paper.list_trades(test_db_session, account) == []
    assert paper.journal_entries(test_db_session, account) == []


def test_risk_rejections_are_journalled(test_db_session) -> None:
    account = _account(test_db_session)
    with pytest.raises(RiskRejection):
        _order(account, test_db_session, stop_loss=101.0)
    events = paper.journal_entries(test_db_session, account)
    assert any(event["rule"] == "invalid_stop" for event in events)


def test_account_state_reports_risk_status(test_db_session) -> None:
    account = paper.reset_account(test_db_session, max_open_positions=1, enforce_session=False)
    _order(account, test_db_session)
    state = paper.account_state(test_db_session, account, now=NOW)
    assert state["risk_status"]["trading_allowed"] is False
    assert "max_open_positions" in state["risk_status"]["blocked_reasons"]
    assert state["real_money"] is False
