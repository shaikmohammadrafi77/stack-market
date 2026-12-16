# Trading System Catalog - Coverage and Honest Status

**Status:** living document, updated 2026-12-16.
**Rule:** an item is only marked Implemented when code exists and tests exist. Everything else is
Partial, Planned, or Blocked. No profit or accuracy is implied by any entry.

Legend: **I** implemented and tested · **P** partial (some logic exists) · **N** not implemented ·
**B** blocked by data/licence/infrastructure.

Implementation locations: `backend/app/services/analysis/`, `backend/app/api/`, `ml/src/`,
`frontend/src/`.

---

## Summary

| Area | I | P | N/B | Main evidence |
|---|---:|---:|---:|---|
| 1. Professional strategies | 9 | 8 | 23 | Turtle, mean reversion, momentum, breakout, pullback, swing/position/intraday context |
| 2. Quantitative algorithms | 6 | 3 | 31 | Indicators, XGBoost pipeline, walk-forward, Monte Carlo risk, PCA-free stats |
| 3. Microstructure | 0 | 2 | 23 | LTPC streaming and tick quality only; no depth/order book |
| 4. Candlestick patterns | 19 | 0 | 43 | `patterns.py` detectors |
| 5. Chart patterns | 14 | 0 | 16 | `mtf_agents.detect_classic_patterns` |
| 6. Harmonic patterns | 11 | 0 | 0 | `harmonic_patterns.py` ratio engine |
| 7. Price action / SMC | 39 | 0 | 0 | `smc.py` reports all 39 concepts; heuristic ones labelled |
| 8. Elliott Wave | 0 | 0 | 10 | Not implemented |
| 9. Indicators | 38 | 4 | 0 | `indicators.py` + `technical_library.py` |
| 10. Regime / macro | 4 | 4 | 12 | ADX regime, volatility, EMA slope; macro unavailable |
| 11. Risk management | 16 | 4 | 0 | `position_sizing.py` + `technical_library.py` + paper gates |
| 12. News / sentiment | 8 | 2 | 10 | RSS ingestion, keyword classification, dedupe, breaking flag |
| 13. AI / ML | 4 | 2 | 19 | XGBoost pipeline, walk-forward, calibration pending |
| 14. Backtesting | 13 | 4 | 3 | `backtest.py`, `engine_backtest.py` |
| 15. Multi-timeframe | 9 | 0 | 0 | Nine-frame engine |
| 16. Decision outputs | 14 | 4 | 2 | Alerts and decision states |

Counts are approximate groupings of the supplied list; they are not accuracy claims.

---

## 1. Professional Trading Strategies

**Implemented as rules:** trend following (EMA/SMA structure gate), breakout trading, pullback
trading, momentum, swing and position context, intraday context, mean-reversion signal, Donchian /
Turtle breakout, relative strength versus benchmark.

**Partial:** time-series momentum (return over N bars exists, no portfolio ranking), dual moving
average crossover (EMA20/50 inside scoring), 52-week high momentum (52-week high is displayed and
Donchian 55 is used), VWAP reversion (VWAP exists; reversion rule not enabled), pairs/cointegration
(correlation and beta exist; no cointegration test or pair spread), statistical arbitrage (no
universe-wide residual engine), volatility breakout (ATR exists, no dedicated rule), event/gap
trading (no event calendar), volume/market profile (volume trend only).

**Not implemented / blocked:** cross-sectional momentum ranking, carry, Wyckoff as a full method,
Elliott Wave, Livermore pivotal points as a named system, Soros reflexivity as a testable rule,
fundamental value investing, macro regime allocation, full seasonality, sector rotation, dividend
growth, earnings momentum, PEAD, multi-factor investing, scalping automation.

Cross-sectional and fundamental strategies need a survivorship-bias-free universe and
fundamentals/events feeds, which the project does not have.

## 2. Quantitative Trading Algorithms

**I:** EWMA, linear regression (slope), Monte Carlo simulation (risk), fractional Kelly, triple-barrier
concept (target/stop/time exit in the backtester), meta-labeling concept (gate stack), plus the
indicator math.

**P:** cointegration (correlation/beta only), anomaly detection (tick-quality and data-quality
outliers), ensemble learning (the ML pipeline can only be described as XGBoost).

**N/B:** Kalman filter/smoother, HMM, GARCH, random forest, LightGBM, CatBoost, LSTM, GRU,
Transformer, clustering (K-Means/DBSCAN/hierarchical), Bayesian change-point, genetic algorithms,
reinforcement learning, SVM, PCA, autoencoders, Bayesian regression, Gaussian processes, ARIMA,
SARIMA, VAR, particle filter, DTW, isolation forest, wavelets. None of these is claimed.

## 3. Institutional Trading and Market Microstructure

**P:** liquidity sweep/grab detection and failed-retest detection from OHLCV; slippage modelling as
bps in the backtester and contract sizing.

**B:** order-book imbalance, VWAP/TWAP execution, volume/market profile, CVD, footprint, bid-ask
spread, order flow, iceberg/large orders, absorption, aggressive buying/selling, depth, time & sales,
auction imbalance, smart order routing, implementation shortfall, market impact, queue position,
adverse selection. These require Level-2/Level-3 data that the project does not have.

Upstox LTPC streaming is used for live price and tick quality, not for depth analysis.

## 4. Candlestick Patterns

**I (19):** Doji, Hammer, Hanging Man, Shooting Star, Inverted Hammer, Bullish Engulfing, Piercing,
Bearish Engulfing, Dark Cloud Cover, Tweezer Top, Tweezer Bottom, Morning Star, Evening Star,
Bullish/Bearish Marubozu, Rising/Falling Three Methods, Three White Soldiers, Three Black Crows.

**N:** all other named variants (harami, abandoned baby, kicker, belt hold, counterattack, ladder
bottom, stick sandwich, breakaway, advance block, deliberation, upside gap two crows, identical
three crows, long-legged doji, rickshaw man, spinning top, high-wave, inside/outside bar, four-price
doji, opening/closing marubozu, and the rest). Adding detectors is mechanical but each needs its own
geometry test with context.

## 5. Technical Chart Patterns

**I (14):** Head and Shoulders, Inverse Head and Shoulders, Double Top, Double Bottom, Ascending
Triangle, Descending Triangle, Symmetrical Triangle, Rising Wedge, Falling Wedge, Bull Flag, Bear
Flag, Bull Pennant, Bear Pennant, Cup and Handle.

Each record includes formation dates, boundaries, confirmation and invalidation levels, volume,
status (FORMING/CONFIRMED/FAILED/INVALIDATED) and historical-example slots.

**N:** Triple Top/Bottom, Rounding Top/Bottom, Diamond, Bump and Run, Island/V reversals, Rectangle,
Inverse Cup and Handle, Measured Move, Three Drives.

## 6. Harmonic Trading Patterns

**I (11):** Gartley, Bat, Butterfly, Crab, Deep Crab, Shark, Cypher, ABCD, Three Drives, Alternate
Bat, Five-Zero. One ratio engine (`harmonic_patterns.py`) detects XABCD / ABCD pivots from
confirmed swings and reports measured ratios, allowed ranges, PRZ, confirmation, invalidation,
volume, status and historical-example slots.

Harmonic geometry is a hypothesis, not a prediction; no hit rate or accuracy is claimed. Tests use
deterministic zigzag frames and cover the registry, a bullish Gartley, a bearish mirror and short
history.

## 7. Advanced Price Action and Smart Money Concepts

**I:** all 39 catalogued concepts are reported by `smc.py`: breakout, breakdown, false
breakout/breakdown, bull/bear trap, liquidity sweep/grab, support/resistance/breakout retest, failed
retest, CHoCH, BOS, MSS, equal highs/lows, swing high/low, order block, breaker block, mitigation
block, FVG, imbalance, premium/discount, equilibrium, inducement, displacement, supply/demand zone,
previous day/week/month high and low, and Asian/London/New York session ranges.

Each concept returns DETECTED, NOT_DETECTED or UNAVAILABLE with evidence. Order-block,
inducement, breaker and mitigation detection are OHLCV heuristics, not proof of intent. Session
ranges are UTC windows and are UNAVAILABLE when the data has no rows in that window. Order-book
concepts (icebergs, queue position, absorption) belong to section 3 and remain blocked.

## 8. Elliott Wave Patterns

**N:** impulse, leading/ending diagonal, zigzag, flat, expanded/running flat, triangle, double/triple
three. Elliott labelling is subjective without a formal counting algorithm; the project does not
pretend to have one.

## 9. Technical Indicators and Calculations

**I:** SMA, EMA, WMA, HMA, VWAP, RSI, Stochastic RSI, Stochastic, MACD, ADX, DMI, Bollinger Bands,
Keltner Channels, Donchian Channels, ATR, Supertrend, Parabolic SAR, Ichimoku, CCI, Williams %R,
MFI, OBV, A/D Line, CMF, ROC, Momentum, Relative Volume, Average Volume, Volume Oscillator,
Fibonacci Retracement/Extension, Pivot Points, Standard Deviation, Z-Score, Historical Volatility,
Beta, Alpha, Sharpe, Sortino, Maximum Drawdown, VaR, CVaR.

All are in `indicators.py` or `technical_library.py` and covered by deterministic tests. Indicator
presence does not mean every one is wired into a live trading rule.

## 10. Market Regime and Macro Analysis

**I:** trending/ranging/transition detection (ADX >25 / <20 / 20-25), high/low volatility via ATR and
annualised volatility, transition state.

**P:** growth/inflation quadrant (macro regime is explicitly UNAVAILABLE without genuine series),
interest-rate/inflation/GDP/central-bank analysis (no data feed), VIX (no configured feed), global and
cross-asset correlation (benchmark correlation exists).

**B:** Fed/RBI policy analysis, bond yields, DXY, economic/earnings calendars, sector rotation.
The UI displays `MACRO REGIME UNAVAILABLE` rather than inventing a quadrant. Reflexivity is labelled
`PRICE_ONLY` unless documented fundamental information is supplied.

## 11. Risk Management Algorithms

**I:** fixed-fractional sizing, ATR-based sizing, volatility-based sizing, Kelly and fractional Kelly,
risk parity, equal-risk contribution (covariance, MRC, CRC), maximum drawdown control, VaR, CVaR,
expected shortfall, dynamic/trailing stop rules, time-based stop, portfolio heat, exposure limits,
leverage/margin checks, Monte Carlo risk simulation.

Risk gates in paper trading enforce stop-loss, minimum R:R, daily loss, drawdown, max positions and
cooldown. Real-money execution is disabled.

## 12. News and Sentiment Intelligence

**I:** RSS/Atom ingestion, financial news keyword sentiment (positive/negative/neutral), event
classification (high/medium/low impact), US/India/global market tagging, duplicate detection,
breaking-news classification, source and publication time, high-impact context in the forecast.

**P:** news anomaly detection, news-to-price correlation, event-impact forecasting.

**N/B:** ML sentiment, earnings-call/document analysis, social-media sentiment, source-reliability
scoring. A licensed news provider and NLP model are required. No headline is generated locally.

## 13. Advanced AI and Machine Learning

**I:** XGBoost regression in the ML pipeline with walk-forward validation, feature importance from the
model, probability calibration is *not* claimed.

**P:** ensemble prediction (single model only), market-regime classification (rule based), pattern
classification (rule based).

**N:** LightGBM, Random Forest, logistic regression, SVM, LSTM/GRU/Transformer/TFT, HMM, RL (DQN,
PPO, actor-critic), Bayesian prediction, SHAP, concept-drift detection, online learning. None is
claimed as implemented.

## 14. Backtesting and Strategy Validation

**I:** historical backtest, out-of-sample chronological split, walk-forward analysis, rolling window,
transaction costs, slippage, engine attribution, regime attribution, trade expectancy, profit factor,
maximum drawdown, no-look-ahead (next-open fills, completed candles), parameter search inside
walk-forward training.

**P:** expanding window, Monte Carlo backtesting, spread modelling, survivorship-bias testing, data
snooping prevention (documented discipline, not automated), parameter sensitivity, strategy
robustness.

Results are in-sample descriptions; they are never presented as future accuracy.

## 15. Recommended Multi-Timeframe Analysis

**I:** 1Y, 1Mo, 1W, 1D, 1H, 30m, 15m, 5m, 1m. `1M` is disambiguated as **1Mo** (month) and **1m**
(minute) in API keys and UI labels.

## 16. AI Trading Agent Decision Outputs

**I:** BUY WATCH, SELL WATCH, BUY/SELL CONFIRMED (decision BUY/SELL), BREAKOUT/BREAKDOWN DETECTED,
BULL/BEAR TRAP DETECTED, BULLISH/BEARISH REVERSAL through pattern status, TREND CONTINUATION/REVERSAL
through regime, STOP-LOSS HIT, TARGET HIT, SIGNAL INVALIDATED, DATA UNAVAILABLE, NO TRADE - STAND
ASIDE.

**P:** HIGH VOLATILITY WARNING (ATR is shown, no dedicated alert), NEWS IMPACT WARNING (high-impact
count exists), LIQUIDITY WARNING (no depth data).

Every alert is persisted with a dedupe key and a final outcome; terminal outcomes cannot be reopened.

---

## What would move the needle next

1. A licensed fundamentals/events feed for value, earnings and PEAD strategies.
2. Level-2/order-book data for microstructure items (VWAP execution, CVD, footprint, imbalance).
3. A calibrated ML artifact with out-of-sample probability calibration before any confidence number.
4. More historical intraday data to validate 15m/5m engines out of sample.

Until then, the honest output remains: real data analysis, explicit unavailability, and NO TRADE
when the evidence does not qualify.
