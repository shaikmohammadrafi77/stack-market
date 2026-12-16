# Strategy Rules (Implemented)

All rules below are deterministic and unit-testable. Parameters are defaults; the API exposes them
where practical. No rule claims predictive certainty.

## 1. Indicator definitions

| Indicator | Definition used |
|---|---|
| SMA(n) | Simple mean of close over n bars |
| EMA(n) | Exponential mean, `alpha = 2/(n+1)` |
| RSI(14) | Wilder smoothing of average gains/losses |
| MACD | EMA12 − EMA26; signal = EMA9 of MACD; histogram = MACD − signal |
| ATR(14) | Wilder smoothing of true range |
| ADX(14) | Wilder DI+/DI− and DX smoothing |
| Volume average | SMA(volume, 20) |
| Realized volatility | Std. dev. of log returns × √annualization |

Indicators return `NaN` until their window is warm. `NaN` is never converted to zero.

## 2. Long-term regime (1Y, 1Mo, 1W, 1D)

Each timeframe is analysed on its own aggregated candles.

### 2.1 Score components

Start at 0; clamp final score to [−100, +100].

| Condition | Points |
|---|---|
| close > SMA50 | +15 |
| close > SMA200 | +15 |
| EMA20 > EMA50 | +10 |
| SMA50 rising over 5 bars | +10 |
| RSI ≥ 55 | +10 |
| RSI ≤ 45 | −10 |
| MACD histogram > 0 | +10 |
| ADX ≥ 20 and DI+ > DI− | +10 |
| ADX ≥ 20 and DI− > DI+ | −10 |
| Structure: higher highs + higher lows | +20 |
| Structure: lower highs + lower lows | −20 |
| Volume rising with price | +5 |
| Price up, volume falling (divergence) | −5 |

### 2.2 Regime mapping

| Score | Regime |
|---|---|
| ≥ 60 | strong_bullish |
| 20 … 59 | weak_bullish |
| −19 … 19 | sideways |
| −59 … −20 | weak_bearish |
| ≤ −60 | strong_bearish |

If the timeframe has fewer than its minimum candle count, the result is
`status = insufficient_data` with no regime. Yearly candles from 10 years of daily data are flagged
`limited_history` and skip indicators requiring long windows.

### 2.3 Gate usage

- `strong_bearish` on 1D/1W blocks BUY. `strong_bullish` blocks SELL.
- `weak_bearish` requires 1H bearish evidence or negative dependency for SELL; it does not block BUY
  by itself.
- 1Mo/1Y provide context; they cannot override a contradictory 1D/1W pair.

## 3. Candlestick patterns (1H primary, also usable on any timeframe)

### 3.1 Geometry

For each candle:

```
range = high - low
body  = |close - open|
upper = high - max(open, close)
lower = min(open, close) - low
body_ratio = body / range
upper_ratio = upper / range
lower_ratio = lower / range
```

### 3.2 Detection rules (completed candles)

**Indecision**

| Pattern | Rule (summary) |
|---|---|
| Doji | range > 0, body_ratio ≤ 0.10 (open and close nearly equal) |

**Reversals**

| Pattern | Rule (summary) |
|---|---|
| Hammer | lower ≥ 2×body, upper ≤ 0.4×body, body_ratio ≤ 0.4, prior trend down |
| Inverted Hammer | upper ≥ 2×body, lower ≤ 0.4×body, body_ratio ≤ 0.4, prior trend down |
| Shooting Star | upper ≥ 2×body, lower ≤ 0.4×body, body near low, prior trend up |
| Hanging Man | lower ≥ 2×body, upper ≤ 0.4×body, body near high, prior trend up |
| Bullish Engulfing | prev bearish, current bullish, current body engulfs prev body, prior trend down |
| Bearish Engulfing | mirror of above |
| Morning Star | bearish long, small middle body, bullish close above first body midpoint |
| Evening Star | mirror of above |
| Tweezer Bottom | two lows within 0.15×ATR, second candle bullish, prior trend down |
| Tweezer Top | two highs within 0.15×ATR, second candle bearish, prior trend up |
| Piercing | prev bearish, current opens below prev close, closes above prev body midpoint |
| Dark Cloud Cover | mirror of above |

**Continuations**

| Pattern | Rule (summary) |
|---|---|
| Rising Three Methods | long bullish, 3 small bearish candles inside its range, final bullish close above first close |
| Falling Three Methods | mirror |
| Bullish Marubozu | bullish, body_ratio ≥ 0.9 |
| Bearish Marubozu | bearish, body_ratio ≥ 0.9 |
| Three White Soldiers | 3 bullish candles, each higher close, opens inside prior body, small upper shadows |
| Three Black Crows | mirror |

### 3.3 Mandatory context

Every detection records:

- body/range ratio, upper/lower shadow percentages,
- prior trend (10-bar slope + structure),
- distance to nearest support/resistance in ATR units,
- volume confirmation (`volume ≥ 1.5 × 20-bar average`),
- momentum confirmation (MACD histogram direction),
- confirmation status: `confirmed`, `unconfirmed`, or `provisional` (last unfinished candle).

A pattern without context support is recorded as **evidence only** and subtracts from confluence.
It never directly emits BUY/SELL.

### 3.4 Historical performance

For each pattern name, the analyzer computes an **in-sample** descriptive statistic over the
available dataset: directional hit rate and mean forward return over 3 bars. Output includes
`sample_size` and `in_sample: true`. It is not an out-of-sample accuracy claim.

## 4. Market dependency (30m, 15m)

Benchmark: NIFTY 50 (`^NSEI`). Optional sector benchmark when a verified ticker is supplied.

- Align stock and benchmark bars by exact timestamp (inner join).
- Log returns `ln(close_t / close_{t-1})`.
- Rolling Pearson correlation over the last 60 bars (30m) / 120 bars (15m).
- Relative strength: stock cumulative return − benchmark cumulative return over 50 bars.
  - `> +1%` → outperforming; `< −1%` → underperforming; else inline.
- Volume expansion: last volume / 20-bar average.
- Price–volume divergence: price up with volume trend down, or price down with volume trend up.
- Trend alignment: stock regime vs benchmark regime.
- Breadth (scanner only): percentage of scanned stocks above their 20-bar EMA.

Correlation is reported with the explicit note: **correlation is not causation** and is regime
dependent.

## 5. 5-minute setups

A setup is a hypothesis, not a signal. Detection requires completed bars.

| Setup | Long condition |
|---|---|
| Breakout | close > prior 20-bar high and volume ≥ 1.5× average |
| Breakdown | close < prior 20-bar low and volume ≥ 1.5× average |
| Retest | breakout occurred within 5 bars; low touches level ± 0.3×ATR; close holds above |
| Support rejection | low within 0.5×ATR of support; bullish close; lower shadow ≥ body |
| Resistance rejection | high within 0.5×ATR of resistance; bearish close; upper shadow ≥ body |
| Pullback | EMA20 > EMA50; close within 0.5×ATR of EMA20; RSI 40–60; higher lows |
| Trend continuation | EMA20 > EMA50 > SMA50; higher highs/lows; close above EMA20 |

Short-side conditions mirror each rule.

### 5.1 Risk levels

For a long:

```
entry      = current close (entry zone ±0.15%)
stop       = min(recent swing low, entry − 1.5×ATR)
risk       = entry − stop
target 1   = entry + 1.5 × risk
target 2   = entry + 2.5 × risk
RR         = (target1 − entry) / risk
```

Short side mirrors. Trade is rejected when:

- RR < 1.5,
- stop is on the wrong side of entry,
- targets are not above/below entry as appropriate,
- the setup has no higher-timeframe permission.

### 5.2 Invalidation

- Long: close below stop, or failure to hold the breakout/retest level for 2 consecutive bars.
- Short: close above stop, or failure to hold the breakdown level.
- Time stop: setup expires after 6 bars (30 minutes on 5m) if not triggered.

## 6. Decision engine

### 6.1 Inputs and gates

1. **Data quality**: all required frames present, fresh, and valid.
2. **Long-term gate**: 1D + 1W regime, with 1Mo/1Y context.
3. **1H evidence**: confirmed pattern and/or trend structure.
4. **Dependency gate**: 30m/15m RS and alignment.
5. **5m setup**: direction, RR, invalidation.
6. **1m execution**: momentum confirmation; can only confirm/delay.

### 6.2 Decision rules

| Condition | Decision |
|---|---|
| Missing/stale/invalid data, or no playbook permission | NO TRADE |
| No valid 5m setup | NO TRADE |
| Setup valid, higher timeframes aligned, 1m confirming | BUY or SELL |
| Setup valid but 1H/dependency mixed, or 1m opposing | WAIT |
| Strong higher-timeframe opposition | WAIT (counter-trend) or NO TRADE |
| RR < 1.5 | NO TRADE |

`WAIT` means conditions may improve; it includes the trigger level to watch. `NO TRADE` means the
current structure is unusable/unsafe or data is insufficient.

### 6.3 Confidence vs confluence

- `confidence` is **null** and `confidence_status = "uncalibrated"` until a calibration artifact
  exists from out-of-sample trades. No percentage is invented.
- `confluence_score` is a transparent 0–100 weighted checklist (trend, pattern, dependency, setup,
  execution, data quality). It is explicitly labelled rule-based, not a probability.
- Evidence arrays `reasons_for` and `reasons_against` list the exact checks.

### 6.4 Output

Ticker, current price, timestamp, overall direction, per-timeframe regimes, pattern evidence,
dependency evidence, entry/stop/targets, RR, confluence score, reasons for/against, expiry and
invalidation. If no actionable setup, price levels are `null`.

## 7. Paper trading rules

- Default capital: ₹1,00,000 (paper).
- Risk per trade: 1% of equity (configurable).
- Position size: `floor(equity × risk% / |entry − stop|)`, capped by available cash.
- Max open positions: 5.
- Max daily loss: 3% of starting-of-day equity.
- Max drawdown: 10% from peak equity.
- Cooldown: after 2 consecutive losses, 30 minutes / no new trades.
- Minimum RR: 1.5.
- Session: NSE 09:15–15:30 IST, weekdays.
- Every order is validated; rejected orders return the exact rule violated.
- No real-money execution path exists.

## 8. Backtest strategy (baseline)

Long-only trend-following, one position at a time, daily bars:

- Entry: next open after a close above the prior 20-day high, with close > SMA200 and SMA50 rising.
- Initial stop: entry − 2×ATR14.
- Target: entry + 3×ATR14 (RR 1.5).
- Exit: stop, target, or close below SMA50 after at least 3 bars.
- Costs: brokerage + taxes + slippage + spread applied to both sides (default 10 bps per side total
  plus 5 bps slippage).
- No look-ahead: signal at close `t`, fill at open `t+1`.
- Walk-forward: chronological 60% train / 20% validation / 20% test; parameter grid selected on
  train, checked on validation, reported on test. Full-sample metrics are also reported but the
  headline is out-of-sample.
- Benchmark: buy-and-hold over the same test window.

These rules are a baseline for research, not a promise of profitability.
