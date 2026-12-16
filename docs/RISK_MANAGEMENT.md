# Risk Management

**Default mode: paper trading only.** No broker order-placement endpoint is implemented, and no
real-money execution can be enabled from the UI.

## 1. Risk configuration

| Setting | Default | Where enforced |
|---|---|---|
| Initial capital | ₹1,00,000 | paper account |
| Risk per trade | 1.0% of equity | position sizing |
| Maximum daily loss | 3.0% of start-of-day equity | order gate |
| Maximum open positions | 5 | order gate |
| Maximum drawdown | 10.0% from peak equity | order gate |
| Consecutive-loss cooldown | 2 losses → 30 minutes | order gate |
| Minimum risk/reward | 1.5 | setup + order gate |
| Trading session | Mon–Fri 09:15–15:30 IST | order gate |
| Maximum single position notional | 100% of cash | sizing cap |
| Stop-loss | mandatory | order validation |

All limits are configurable per paper account; the values above are defaults.

## 2. Position sizing

```
risk_amount = equity × risk_per_trade_pct / 100
per_share_risk = |entry − stop|
quantity = floor(risk_amount / per_share_risk)
quantity = min(quantity, floor(cash / entry))
```

Rejections:

- `per_share_risk <= 0` → invalid stop,
- `quantity < 1` → capital too small for the risk distance,
- quantity would exceed available cash → capped/rejected,
- stop on the wrong side of entry → rejected.

## 3. Order validation sequence

1. Account exists and is active.
2. Session is open (if session restriction enabled).
3. Stop-loss present and valid for the side.
4. Target 1 present, correct side, and RR ≥ minimum.
5. Open positions < maximum.
6. Daily realized loss < maximum daily loss.
7. Drawdown from peak equity < maximum drawdown.
8. Cooldown after consecutive losses has elapsed.
9. Sufficient cash for the sized position.
10. Persist trade + journal event atomically.

Every rejection returns a stable machine-readable `rule` plus a human explanation. No partial order
is created.

## 4. Daily loss and drawdown

- **Start-of-day equity** is recorded on the first account access of the day (UTC date; documented).
- **Daily loss** = start-of-day equity − current equity (realized + open mark-to-market when marking).
- If daily loss ≥ 3%, new entries are blocked until the next UTC day. Existing positions can still
  be closed/marked.
- **Peak equity** is the maximum equity observed. Drawdown = (peak − equity) / peak. At ≥10%, new
  entries are blocked and the account is flagged `drawdown_breach`.

## 5. Cooldown

Two consecutive closed losses set `cooldown_until = now + 30 minutes`. During cooldown, new entries
are rejected with `rule = "cooldown"`. A winning trade resets the consecutive-loss counter.

## 6. Stop-loss and targets

- Stops are mandatory and stored with the trade.
- Mark-to-market checks the current price:
  - long: price ≤ stop → close at stop (or supplied price), `exit_reason = "stop_loss"`;
    price ≥ target1 → optional partial/full close at target (`exit_reason = "target_1"`).
  - short: mirrored.
- The engine does **not** silently widen a stop. A stop breach is a loss, not a re-entry signal.
- Slippage in paper mode is configurable; default 0 for paper fills unless the caller supplies a
  worse price. Backtests apply explicit slippage.

## 7. Signal-level risk

- No setup with RR < 1.5 is actionable.
- Entry zones are bounded (±0.15%); chasing beyond the zone is a WAIT, not a BUY.
- Signals expire after 6 five-minute bars (30 minutes).
- Conflicting timeframes force WAIT/NO TRADE.
- Missing/stale data forces NO TRADE.
- 1m data can only confirm/delay, never widen risk or override the daily trend.

## 8. Portfolio-level safeguards

- Maximum 5 concurrent paper positions (default).
- No averaging down: a new order for an already-open ticker is rejected
  (`rule = "position_already_open"`).
- Exposure is capped by cash; the paper account cannot go negative from entries.
- Realized PnL, win rate, profit factor and max drawdown are computed from closed trades.
- A `risk_status` block is returned with every account response:
  `trading_allowed`, `blocked_reasons`, `daily_loss_pct`, `drawdown_pct`, `open_positions`.

## 9. Backtest risk modelling

- One position at a time, fixed fractional risk sizing (default 1%).
- Stop/target fills at the level with slippage; gaps fill at the next available open, not the stop
  price (conservative).
- Brokerage + taxes + slippage applied to entry and exit.
- No leverage.
- Metrics include max drawdown, Sharpe, Sortino, expectancy and profit factor.
- Out-of-sample results are the headline; in-sample results are labelled.

## 10. Operational limits and honest labelling

- `confidence` is uncalibrated until an OOS calibration artifact exists; the UI shows
  “uncalibrated”.
- Paper fills are simulated; they are not evidence of real execution quality.
- Data can be delayed, cached or end-of-day; every response includes source/freshness metadata.
- The system never promises accuracy and never invents prices, candles or backtest results.
- If the data provider fails or the token expires, the correct outcome is no new trade — not a
  synthetic one.
