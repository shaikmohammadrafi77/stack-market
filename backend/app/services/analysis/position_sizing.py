"""Position sizing, contract arithmetic, risk parity and portfolio risk limits.

All calculations are deterministic. When contract specifications or reliable
inputs are missing the result is explicitly UNAVAILABLE - the code never
substitutes an index's ATR for an option premium's ATR, and never turns missing
volume into a confirmation.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(float(value), digits)


@dataclass(frozen=True)
class ContractSpec:
    """Actual contract terms. Defaults describe a cash equity in units."""

    point_value: float = 1.0
    lot_size: int = 1
    tick_size: float = 0.05
    multiplier: float = 1.0
    currency: str = "INR"
    brokerage_per_lot: float = 0.0
    taxes_per_lot: float = 0.0
    slippage_ticks: float = 0.0

    def validate(self) -> list[str]:
        problems: list[str] = []
        if self.point_value <= 0:
            problems.append("point_value must be positive.")
        if self.lot_size < 1:
            problems.append("lot_size must be at least 1.")
        if self.tick_size <= 0:
            problems.append("tick_size must be positive.")
        if self.multiplier <= 0:
            problems.append("multiplier must be positive.")
        if self.brokerage_per_lot < 0 or self.taxes_per_lot < 0:
            problems.append("charges cannot be negative.")
        if self.slippage_ticks < 0:
            problems.append("slippage_ticks cannot be negative.")
        return problems


def size_position(
    *,
    equity: float,
    risk_pct: float,
    entry: float,
    stop: float,
    direction: str,
    spec: ContractSpec | None = None,
    available_capital: float | None = None,
) -> dict[str, Any]:
    """Quantity = floor(risk amount / risk per unit), rounded down to lots.

    Risk per unit includes point value, multiplier, slippage and charges. The
    result is UNAVAILABLE when the inputs cannot support a real calculation.
    """
    spec = spec or ContractSpec()
    problems = spec.validate()
    equity_value = _finite(equity)
    risk_value = _finite(risk_pct)
    entry_value = _finite(entry)
    stop_value = _finite(stop)
    side = (direction or "").strip().lower()

    reasons: list[str] = list(problems)
    if equity_value is None or equity_value <= 0:
        reasons.append("equity must be a positive number.")
    if risk_value is None or risk_value <= 0:
        reasons.append("risk_pct must be a positive number.")
    if entry_value is None or stop_value is None or entry_value <= 0 or stop_value <= 0:
        reasons.append("entry and stop must be positive numbers.")
    if side not in {"long", "short"}:
        reasons.append("direction must be long or short.")
    if entry_value is not None and stop_value is not None:
        if side == "long" and stop_value >= entry_value:
            reasons.append("long stop must be below entry.")
        if side == "short" and stop_value <= entry_value:
            reasons.append("short stop must be above entry.")
    if reasons:
        return {
            "available": False,
            "reasons": reasons,
            "contract": asdict(spec),
        }

    risk_amount = equity_value * risk_value / 100.0
    stop_distance = abs(entry_value - stop_value)
    slippage_cost = spec.slippage_ticks * spec.tick_size * spec.point_value * spec.multiplier
    charges_per_unit = (spec.brokerage_per_lot + spec.taxes_per_lot) / max(spec.lot_size, 1)
    risk_per_unit = (
        stop_distance * spec.point_value * spec.multiplier + slippage_cost + charges_per_unit
    )
    if risk_per_unit <= 0:
        return {
            "available": False,
            "reasons": ["risk per unit is zero."],
            "contract": asdict(spec),
        }

    raw_units = int(math.floor(risk_amount / risk_per_unit))
    lots = raw_units // spec.lot_size
    quantity = lots * spec.lot_size
    notes: list[str] = []

    notional_per_unit = entry_value * spec.point_value * spec.multiplier
    if available_capital is not None and notional_per_unit > 0:
        capital_value = _finite(available_capital) or 0.0
        affordable_lots = int(
            math.floor(capital_value / (notional_per_unit * spec.lot_size))
        )
        if affordable_lots < lots:
            lots = max(0, affordable_lots)
            quantity = lots * spec.lot_size
            notes.append("Quantity reduced to fit available capital.")

    estimated_max_loss = quantity * risk_per_unit
    if quantity < 1:
        return {
            "available": False,
            "reasons": ["Risk budget is smaller than one lot at this stop distance."],
            "risk_amount": _round(risk_amount, 2),
            "risk_per_unit": _round(risk_per_unit, 4),
            "quantity": 0,
            "contract": asdict(spec),
            "notes": notes,
        }

    return {
        "available": True,
        "quantity": int(quantity),
        "lots": int(lots),
        "lot_size": spec.lot_size,
        "risk_amount": _round(risk_amount, 2),
        "risk_per_unit": _round(risk_per_unit, 4),
        "estimated_max_loss": _round(estimated_max_loss, 2),
        "notional": _round(quantity * notional_per_unit, 2),
        "charges_estimate": _round(
            lots * (spec.brokerage_per_lot + spec.taxes_per_lot), 2
        ),
        "slippage_per_unit": _round(slippage_cost, 4),
        "formula": "floor(risk_amount / risk_per_unit), then round down to lots",
        "contract": asdict(spec),
        "reasons": [],
        "notes": notes
        + [
            "Simulation only. Broker margin, expiry and liquidity risk are not modelled.",
            "One index point is not assumed to equal one currency unit of derivative exposure.",
        ],
    }


def size_option_position(
    *,
    equity: float,
    risk_pct: float,
    option_premium: float | None,
    option_stop_premium: float | None,
    lot_size: int | None,
    expiry: str | None = None,
    spec: ContractSpec | None = None,
    available_capital: float | None = None,
) -> dict[str, Any]:
    """Size an actual option contract from its premium, never from index ATR."""
    missing: list[str] = []
    if option_premium is None:
        missing.append("option premium")
    if option_stop_premium is None:
        missing.append("option stop premium")
    if lot_size is None:
        missing.append("lot size")
    if not expiry:
        missing.append("expiry")
    if missing:
        return {
            "available": False,
            "reasons": ["POSITION SIZE UNAVAILABLE: missing " + ", ".join(missing) + "."],
            "note": (
                "The index ATR is never used as a proxy for an option premium's ATR."
            ),
        }
    option_spec = ContractSpec(
        point_value=(spec or ContractSpec()).point_value,
        lot_size=int(lot_size),
        tick_size=(spec or ContractSpec()).tick_size,
        multiplier=(spec or ContractSpec()).multiplier,
        currency=(spec or ContractSpec()).currency,
        brokerage_per_lot=(spec or ContractSpec()).brokerage_per_lot,
        taxes_per_lot=(spec or ContractSpec()).taxes_per_lot,
        slippage_ticks=(spec or ContractSpec()).slippage_ticks,
    )
    result = size_position(
        equity=equity,
        risk_pct=risk_pct,
        entry=float(option_premium),
        stop=float(option_stop_premium),
        direction="long",
        spec=option_spec,
        available_capital=available_capital,
    )
    result["expiry"] = expiry
    result["warnings"] = [
        "Option premium risk includes time decay, implied volatility and liquidity risk.",
        "Expiry-day liquidity can be materially worse than the modelled slippage.",
    ]
    return result


# ---------------------------------------------------------------------------
# Risk parity
# ---------------------------------------------------------------------------
def _risk_contributions(weights: np.ndarray, covariance: np.ndarray) -> tuple[np.ndarray, float]:
    portfolio_variance = float(weights @ covariance @ weights)
    portfolio_vol = math.sqrt(portfolio_variance) if portfolio_variance > 0 else 0.0
    if portfolio_vol <= 0:
        return np.zeros_like(weights), 0.0
    marginal = covariance @ weights / portfolio_vol
    component = weights * marginal
    total = float(component.sum())
    return (component / total if total > 0 else np.zeros_like(weights)), portfolio_vol


def risk_parity(
    returns: pd.DataFrame,
    *,
    periods_per_year: float = 252.0,
    max_contribution: float = 0.25,
    target_volatility: tuple[float, float] = (0.10, 0.15),
) -> dict[str, Any]:
    """Covariance-based risk parity with MRC and component risk contributions."""
    if returns is None or returns.empty:
        return {"available": False, "reasons": ["No return history."]}
    clean = returns.dropna(how="all").dropna()
    assets = list(clean.columns)
    if len(assets) < 4:
        return {
            "available": False,
            "reasons": [
                f"Risk parity needs at least 4 holdings to satisfy a 25% contribution cap; got {len(assets)}.",
                "A single-asset portfolio does not satisfy the risk-contribution objective.",
            ],
            "assets": assets,
        }
    if len(clean) < 60:
        return {
            "available": False,
            "reasons": [f"Need at least 60 aligned observations; got {len(clean)}."],
            "assets": assets,
        }
    if clean.std(ddof=1).replace(0, np.nan).isna().any():
        return {
            "available": False,
            "reasons": ["At least one asset has zero or undefined volatility."],
            "assets": assets,
        }

    covariance = clean.cov().to_numpy(dtype=float) * periods_per_year
    volatility = np.sqrt(np.diag(covariance))
    inverse_vol = (1.0 / volatility) / float((1.0 / volatility).sum())
    inv_contrib, inv_port_vol = _risk_contributions(inverse_vol, covariance)

    # Equal-risk-contribution fixed point (long-only, fully invested).
    weights = inverse_vol.copy()
    target = 1.0 / len(assets)
    for _ in range(5000):
        contributions, _ = _risk_contributions(weights, covariance)
        if not np.isfinite(contributions).all():
            break
        adjustment = np.sqrt(target / np.maximum(contributions, 1e-12))
        weights = np.maximum(weights * adjustment, 1e-12)
        weights = weights / weights.sum()
    erc_contrib, erc_port_vol = _risk_contributions(weights, covariance)

    correlation = clean.corr()
    average_correlation = float(
        correlation.to_numpy()[np.triu_indices(len(assets), k=1)].mean()
    )
    max_erc = float(erc_contrib.max())
    within_target = target_volatility[0] <= erc_port_vol <= target_volatility[1]
    return {
        "available": True,
        "assets": assets,
        "observations": int(len(clean)),
        "annualized_volatility": {
            asset: _round(float(value) * 100, 2) for asset, value in zip(assets, volatility)
        },
        "average_correlation": _round(average_correlation, 4),
        "covariance_annualized": [
            [_round(float(value), 8) for value in row] for row in covariance
        ],
        "inverse_volatility": {
            "weights": {asset: _round(float(w), 6) for asset, w in zip(assets, inverse_vol)},
            "portfolio_volatility_pct": _round(inv_port_vol * 100, 2),
            "component_contributions": {
                asset: _round(float(c) * 100, 2) for asset, c in zip(assets, inv_contrib)
            },
            "max_contribution_pct": _round(float(inv_contrib.max()) * 100, 2),
            "meets_25pct_cap": bool(inv_contrib.max() <= max_contribution),
        },
        "equal_risk_contribution": {
            "weights": {asset: _round(float(w), 6) for asset, w in zip(assets, weights)},
            "portfolio_volatility_pct": _round(erc_port_vol * 100, 2),
            "marginal_risk_contribution": {
                asset: _round(float(m * erc_port_vol), 4)
                for asset, m in zip(assets, covariance @ weights / erc_port_vol)
            },
            "component_contributions": {
                asset: _round(float(c) * 100, 2) for asset, c in zip(assets, erc_contrib)
            },
            "max_contribution_pct": _round(max_erc * 100, 2),
            "meets_25pct_cap": bool(max_erc <= max_contribution),
        },
        "portfolio_volatility_within_target": bool(within_target),
        "target_volatility_pct": [target_volatility[0] * 100, target_volatility[1] * 100],
        "rebalance": "weekly",
        "notes": [
            "Weights are derived from the covariance matrix, not only inverse volatility.",
            "Expected returns are not estimated; this is a risk-allocation method, not a return forecast.",
            "Volatility and correlations are sample estimates and can change abruptly.",
        ],
    }


# ---------------------------------------------------------------------------
# Open portfolio risk
# ---------------------------------------------------------------------------
def open_portfolio_risk(
    *,
    equity: float,
    open_positions: list[dict[str, Any]] | None = None,
    proposed_max_loss: float = 0.0,
    max_concurrent_risk_pct: float = 2.0,
    max_positions: int = 5,
    daily_loss_pct: float = 0.0,
    max_daily_loss_pct: float = 3.0,
    drawdown_pct: float = 0.0,
    max_drawdown_pct: float = 10.0,
) -> dict[str, Any]:
    equity_value = _finite(equity) or 0.0
    if equity_value <= 0:
        return {"available": False, "reasons": ["Equity must be positive."]}
    positions = open_positions or []
    open_risk = sum(abs(float(_finite(item.get("max_loss")) or 0.0)) for item in positions)
    proposed = abs(float(_finite(proposed_max_loss) or 0.0))
    capacity = max(0.0, equity_value * max_concurrent_risk_pct / 100.0 - open_risk)
    reasons: list[str] = []
    if len(positions) >= max_positions:
        reasons.append(f"Maximum open positions ({max_positions}) reached.")
    if proposed > capacity:
        reasons.append(
            f"Proposed risk {proposed:.2f} exceeds remaining capacity {capacity:.2f}."
        )
    if daily_loss_pct >= max_daily_loss_pct:
        reasons.append(f"Daily loss {daily_loss_pct:.2f}% reached the limit.")
    if drawdown_pct >= max_drawdown_pct:
        reasons.append(f"Drawdown {drawdown_pct:.2f}% reached the limit.")
    return {
        "available": True,
        "equity": _round(equity_value, 2),
        "open_positions": len(positions),
        "open_risk": _round(open_risk, 2),
        "open_risk_pct": _round(open_risk / equity_value * 100, 4),
        "proposed_risk": _round(proposed, 2),
        "remaining_capacity": _round(capacity, 2),
        "remaining_capacity_pct": _round(capacity / equity_value * 100, 4),
        "max_concurrent_risk_pct": max_concurrent_risk_pct,
        "accepted": not reasons,
        "reasons": reasons,
        "note": "Unused risk capacity is not a reason to take a trade.",
    }
