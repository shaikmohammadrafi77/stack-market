# Trading Research: Principles, Evidence, and Measurable Rules

**Status:** Research synthesis for an educational, paper-trading system.
**Method:** Public book descriptions, author interviews/talks, publisher summaries, widely documented
technical-analysis concepts, and official exchange/API documentation. No copyrighted book text is
reproduced, and no claim is made that any author endorses this implementation.

> This project does **not** promise prediction accuracy. It translates selected, publicly documented
> principles into explicit rules, then tests those rules with costs and out-of-sample data. Where a
> principle cannot be measured with the data we have (e.g. intrinsic value), it is **not implemented**
> and is listed as a limitation instead of being faked.

---

## 1. What was studied

| Investor / author | Primary domain | Publicly documented principles used here |
|---|---|---|
| Benjamin Graham / Warren Buffett | Long-term value investing | Margin of safety, capital preservation, business quality/moat, long horizon, avoid speculation |
| Jesse Livermore | Speculative trend trading | Trade with the main trend, buy strength/breakouts, patience, cut losses, let winners run |
| Richard Wyckoff | Price–volume market structure | Accumulation/distribution, supply vs demand, springs and upthrusts, volume confirmation |
| Steve Nison | Japanese candlesticks | Candle psychology, reversal/continuation patterns, context and confirmation |
| John J. Murphy | Technical analysis | Multi-timeframe analysis, trend, support/resistance, volume, intermarket relationships |
| Mark Douglas | Trading psychology | Probabilistic thinking, consistent risk, discipline, accepting individual outcomes |
| Ernest P. Chan | Quantitative/algorithmic trading | Testable rules, transaction costs, stationarity, backtesting discipline, out-of-sample validation |

### Sources consulted (public)

- Graham, *The Intelligent Investor* — publisher descriptions and widely quoted concepts
  (margin of safety, Mr. Market, defensive investor).
- Buffett, Berkshire Hathaway shareholder letters (public letters) — economic moat, long horizon,
  capital preservation, circle of competence.
- Lefèvre, *Reminiscences of a Stock Operator* — public-domain-era summary of Livermore-style trend
  and tape-reading lessons.
- Wyckoff Method summaries published by the Stock Market Institute / Wyckoff Analytics and public
  educational articles on accumulation, distribution, spring and upthrust.
- Nison, *Japanese Candlestick Charting Techniques* — publisher description and public pattern
  references for the named patterns.
- Murphy, *Technical Analysis of the Financial Markets* — publisher description and public summaries
  of trend, support/resistance, volume and multi-timeframe analysis.
- Douglas, *Trading in the Zone* — publisher description and public talks on probabilistic trading.
- Chan, *Algorithmic Trading: Winning Strategies and Their Rationale* and *Quantitative Trading* —
  publisher descriptions and public material on mean reversion, momentum, costs and validation.
- Upstox official API documentation (v3 historical/intraday candles, LTP V3, rate limits).
- NSE archives: current NIFTY 50 constituent CSV (`ind_nifty50list.csv`).

---

## 2. Long-term investing vs short-term trading

The project keeps these two domains separate. Mixing them is a common source of contradictory signals.

### 2.1 Long-term investment principles (Buffett / Graham)

| Principle | Meaning | What this system can measure | What it cannot measure |
|---|---|---|---|
| Margin of safety | Buy below conservative intrinsic value | Nothing directly — no valuation model or fundamentals feed | Fair value, earnings, debt, management quality |
| Economic moat | Durable competitive advantage | Nothing directly | Brand, patents, switching costs |
| Capital preservation | Avoid permanent loss | Drawdown limits, stop-losses, position sizing | Business risk, governance risk |
| Long horizon | Let compounding work | Trend persistence over 1D/1W/1Mo/1Y candles | Future fundamentals |
| Circle of competence | Only trade understood assets | User-controlled watchlist/universe | Understanding itself |

**Decision:** We do **not** pretend to implement value investing. The long-term module is a
*technical regime filter*: it answers "is the multi-month trend supportive?" not "is the business
undervalued?". The UI and docs state this explicitly. Graham/Buffett principles are represented by
capital preservation and risk controls, not by fabricated intrinsic-value scores.

### 2.2 Short-term trading principles (Livermore / Wyckoff / Nison / Murphy)

| Principle | Measurable translation |
|---|---|
| Trade with the trend | Higher-timeframe trend must agree before a 5m entry is actionable |
| Buy strength, not weakness | Breakout requires close above prior 20-bar high with volume expansion |
| Patience | Signals expire; no entry if price has already run beyond the entry zone |
| Cut losses | Hard stop from swing/ATR; trade rejected if stop is invalid or RR < 1.5 |
| Supply/demand | Volume dry-up in ranges, volume expansion on breakouts, springs/upthrusts as failed breaks |
| Candles need context | A hammer alone is not a BUY; it must occur near support in a downtrend with confirmation |
| Multi-timeframe alignment | 1D/1H bias gates 5m setups; 1m only times execution |
| Probabilistic mindset | No certainty language; confluence score is not a probability |

---

## 3. Measurable rules derived from each school

### 3.1 Buffett / Graham → capital preservation layer

- **R1.** Never risk more than a configurable percentage of equity per trade (default 1%).
- **R2.** Enforce a hard stop-loss at order creation; reject orders without one.
- **R3.** Enforce maximum daily loss, maximum open positions and maximum drawdown.
- **R4.** Cooldown after N consecutive losses.
- **R5.** No real-money execution; paper trading only.
- These are testable and are implemented in the paper-trading/risk module.

### 3.2 Livermore → trend and breakout layer

- **R6.** Trend defined by price vs SMA50/SMA200 and EMA20/EMA50 alignment.
- **R7.** Breakout = close above the prior N-bar high (N=20 by default) with volume ≥ 1.5× 20-bar
  average.
- **R8.** No counter-trend 5m entry while the 1D trend is strongly opposite.
- **R9.** Signal expiry: a 5m setup is valid for a bounded number of bars (default 6 bars / 30 min).

### 3.3 Wyckoff → price–volume layer

- **R10.** Range contraction: volume in the last 10 bars below its 50-bar average.
- **R11.** Spring: price breaks below a support level then closes back above it within 1–2 bars.
- **R12.** Upthrust: price breaks above resistance then closes back below it within 1–2 bars.
- **R13.** Distribution warning: price makes higher highs while volume and momentum decline.
- **R14.** Accumulation warning: price makes lower lows while selling volume contracts.
- These are detected from OHLCV only; no order-book or intraday tick data is available.

### 3.4 Nison → candlestick layer

- **R15.** Detect 18 named patterns (12 reversal, 6 continuation) with explicit geometry.
- **R16.** Every pattern records body/range ratio, upper/lower shadow percentages, prior trend,
  support/resistance context, volume confirmation and momentum confirmation.
- **R17.** A pattern is **provisional** on an unfinished candle and **confirmed** only after the next
  completed candle validates it. Provisional patterns never generate an actionable signal.
- **R18.** In-sample forward statistics (directional hit rate over 3 bars) are reported with sample
  size and labelled in-sample; they are not presented as predictive accuracy.

### 3.5 Murphy → multi-timeframe and levels layer

- **R19.** Nine timeframes each have a distinct responsibility (see architecture doc).
- **R20.** Support/resistance levels come from clustered swing pivots within an ATR tolerance; levels
  are scored by touches and recency.
- **R21.** 30m/15m dependency analysis compares the stock with NIFTY 50 using aligned returns.
- **R22.** Correlation is reported as a descriptive statistic, never as causation.

### 3.6 Douglas → decision discipline

- **R23.** Four decisions only: BUY, SELL, WAIT, NO TRADE.
- **R24.** Conflicting timeframes force WAIT or NO TRADE.
- **R25.** Missing/stale data forces NO TRADE.
- **R26.** Confidence is not invented: the system exposes a rule-based **confluence score** and
  explicitly reports `confidence_status = "uncalibrated"` until out-of-sample calibration exists.

### 3.7 Chan → validation layer

- **R27.** Signals are evaluated on completed candles; execution occurs on the next bar.
- **R28.** Backtests include brokerage, taxes, slippage and spread assumptions.
- **R29.** Chronological train/validation/out-of-sample splits and walk-forward evaluation.
- **R30.** Results are only reported for the exact data, period and costs used; no extrapolation.

---

## 4. Timeframe responsibilities

| Timeframe | Role | Primary questions | Cannot be used for |
|---|---|---|---|
| 1Y (yearly candles) | Secular regime | Is the multi-year structure rising or falling? | Tactical timing |
| 1Mo (monthly candles) | Primary trend | Is the primary trend intact? | Intraday entries |
| 1W (weekly candles) | Intermediate trend | Is the intermediate trend aligned? | Exact stop placement |
| 1D (daily candles) | Trading bias | Is the daily trend/regime supportive? | 1m execution |
| 1H | Candle intelligence | Which patterns/confirmations exist? | Overriding the daily trend |
| 30M | Market dependency | Is the stock moving with NIFTY/sector? | Standalone entries |
| 15M | Market dependency | Is relative strength/weakness persistent? | Standalone entries |
| 5M | Setup | Where is entry, stop, target? | Deciding direction alone |
| 1m | Execution | Is momentum confirming right now? | Overriding higher timeframes |

The label `1M` is ambiguous. In the UI, **1Mo** means monthly candles and **1m** means one-minute
candles. The backend keys are explicit: `1Y`, `1MO`, `1W`, `1D`, `1H`, `30M`, `15M`, `5M`, `1MIN`.

---

## 5. What is deliberately not implemented / claimed

- **No intrinsic value or fundamentals model.** No P/E, earnings, debt or management data is
  available in this project.
- **No news/sentiment trading.** No news feed is configured.
- **No order-book/tape reading.** Only OHLCV candles and quotes.
- **No promise of accuracy.** Win rates vary by regime, costs and sample.
- **No calibrated confidence.** The current confluence score is a transparent checklist, not a
  probability. Calibration requires sufficient out-of-sample trades and is a documented next step.
- **No real-money execution.** Broker execution is disabled by design.
- **No sector rotation model beyond available index benchmarks.** Sector indices are used only when
  a verified benchmark ticker is supplied.
- **No survivorship-bias-free historical universe.** Current constituents are used for the scanner;
  historical delisted constituents are not available through the current data provider.

---

## 6. Design consequences

1. Signals are **gated**, not voted into existence: higher timeframes can veto a 5m setup.
2. Candlestick patterns are **evidence**, not commands.
3. The 1m timeframe can only confirm or delay execution; it cannot flip a daily downtrend into a BUY.
4. Every output separates **facts** (prices, indicators, detected patterns) from **interpretation**
   (regime labels, confluence score, decision).
5. Missing data is a first-class outcome: the API returns data-quality flags and NO TRADE rather than
   interpolating or inventing candles.
6. Performance claims are only made from the backtest report, with the exact period and costs.

---

## 7. References

- Graham, B. *The Intelligent Investor* (1949; revised editions).
- Buffett, W. *Berkshire Hathaway Shareholder Letters* (public archive).
- Lefèvre, E. *Reminiscences of a Stock Operator* (1923).
- Wyckoff, R. D. *The Day Trader's Bible* / Wyckoff Method course material (public summaries).
- Nison, S. *Japanese Candlestick Charting Techniques* (1991; 2nd ed. 2001).
- Murphy, J. J. *Technical Analysis of the Financial Markets* (1999).
- Douglas, M. *Trading in the Zone* (2000).
- Chan, E. P. *Algorithmic Trading: Winning Strategies and Their Rationale* (2013);
  *Quantitative Trading* (2008; 2nd ed. 2021).
- Upstox Developer API documentation:
  `https://upstox.com/developer/api-documentation/` (historical candles v3, intraday v3, LTP v3,
  rate limits).
- NSE Indices constituent file:
  `https://archives.nseindia.com/content/indices/ind_nifty50list.csv`.
