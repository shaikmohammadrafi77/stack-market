# Multi-Timeframe Analysis Architecture

## 1. Scope and non-goals

**Scope:** add a research/analysis layer on top of the existing Stock Predictor. It consumes real
OHLCV data, computes indicators, detects patterns, evaluates market dependency, proposes 5m setups,
combines nine timeframes into one decision, supports a NIFTY-50 scanner, paper trading and
backtesting.

**Non-goals:** changing the existing prediction model, `/predict`, authentication or provider policy;
real-money order execution; fabricating missing candles or prices; claiming calibrated accuracy.

## 2. High-level data flow

```
                        ┌──────────────────────────────┐
                        │ MarketDataService            │
   Upstox v3 ──────────►│  - daily (10y)               │
   Yahoo (existing) ───►│  - 5m intraday (30d)         │
                        │  - 1m execution (5d)         │
                        │  - TTL cache + metadata      │
                        └──────────────┬───────────────┘
                                       │ normalized OHLCV
                                       ▼
   ┌───────────────┬───────────────┬───────────────┬───────────────┐
   │ Timeframes    │ Indicators    │ Patterns      │ Structure     │
   │ aggregation   │ SMA/EMA/RSI   │ 18 patterns   │ swings/S-R    │
   └───────┬───────┴───────┬───────┴───────┬───────┴───────┬───────┘
           └───────────────┴───────────────┴───────────────┘
                                       │
                    ┌──────────────────┴───────────────────┐
                    ▼                                      ▼
        ┌─────────────────────┐                 ┌─────────────────────┐
        │ LongTermAnalyzer    │                 │ DependencyAnalyzer  │
        │ 1Y/1Mo/1W/1D        │                 │ 30M/15M vs NIFTY    │
        └──────────┬──────────┘                 └──────────┬──────────┘
                   │                                       │
                   ▼                                       ▼
        ┌─────────────────────┐                 ┌─────────────────────┐
        │ HourlyAnalyzer      │                 │ SetupAnalyzer (5m)  │
        │ patterns + context  │                 │ entry/SL/target/RR  │
        └──────────┬──────────┘                 └──────────┬──────────┘
                   └──────────────────┬────────────────────┘
                                      ▼
                        ┌───────────────────────────┐
                        │ DecisionEngine            │
                        │ BUY / SELL / WAIT / NO    │
                        │ TRADE + evidence + gates  │
                        └─────────────┬─────────────┘
                                      ▼
             ┌────────────────┬───────────────┬────────────────┐
             ▼                ▼               ▼                ▼
        /api/analysis    /api/candles    /api/scanner     /api/paper, /api/backtest
```

## 3. Backend modules (all under `backend/app/services/`)

| Module | Responsibility |
|---|---|
| `market_data.py` | Provider bridge, daily/intraday acquisition, TTL cache, metadata, aggregation helpers |
| `analysis/indicators.py` | SMA, EMA, RSI (Wilder), MACD, ATR, ADX/DI, volume averages, returns, volatility |
| `analysis/patterns.py` | 18 candlestick detectors, confirmation status, context, in-sample forward stats |
| `analysis/timeframes.py` | Timeframe registry, OHLCV resampling, validation |
| `analysis/structure.py` | Swing pivots, HH/HL/LH/LL, support/resistance clustering, breakouts, springs/upthrusts |
| `analysis/trend.py` | Long-term regime scoring for 1Y/1Mo/1W/1D |
| `analysis/dependency.py` | NIFTY/sector relative strength, rolling correlation, alignment, volume divergence |
| `analysis/setups.py` | 5m breakout/breakdown/retest/rejection/pullback setups with risk levels |
| `analysis/decision.py` | Gating rules, BUY/SELL/WAIT/NO TRADE, evidence, confluence score |
| `analysis/engine.py` | Orchestration and serialization into the API response |
| `analysis/universe.py` | Live NIFTY-50 constituent fetch (NSE CSV) with honest failure |
| `analysis/scanner.py` | Bounded parallel scan, ranking, breadth |
| `analysis/paper.py` | Paper account, orders, sizing, risk gates, journaling, mark-to-market |
| `analysis/backtest.py` | Event-driven daily backtester, costs, walk-forward, metrics |

The existing `prediction_service.py`, `providers/upstox_provider.py` (except additive candle helpers)
and `/predict` route remain behaviourally unchanged.

## 4. Data contract

Every candle frame:

```
timestamp : timezone-aware UTC (pandas datetime64[ns, UTC])
open, high, low, close, volume : float64
sorted ascending, duplicate timestamps removed, rows without close dropped
attrs: source, source_note, currency, fetched_at, stale, interval
```

Validation rejects:

- missing OHLC columns,
- non-positive prices,
- high < max(open, close), low > min(open, close),
- duplicate timestamps (last wins),
- rows with NaN close.

Missing candles are **never interpolated**. Gaps caused by holidays/sessions remain gaps. If a
timeframe has too few candles, its analysis reports `insufficient_data` instead of a verdict.

## 5. Timeframe registry

| API key | UI label | Source base | Aggregation | Minimum candles for indicators | Responsibility |
|---|---|---|---|---|---|
| `1Y` | 1Y | daily | yearly | 3 | secular structure |
| `1MO` | 1Mo | daily | monthly | 30 | primary trend |
| `1W` | 1W | daily | weekly (W-FRI) | 30 | intermediate trend |
| `1D` | 1D | daily | none | 60 | trading bias |
| `1H` | 1H | 5m | 60-minute buckets | 60 | candle intelligence |
| `30M` | 30m | 5m | 30-minute buckets | 60 | dependency |
| `15M` | 15m | 5m | 15-minute buckets | 60 | dependency |
| `5M` | 5m | 5m | none | 60 | setup |
| `1MIN` | 1m | 1m | none | 30 | execution |

`1M` is disambiguated as **1Mo** (monthly) vs **1m** (one minute) in every API/UI label.

Aggregation uses clock-aligned floor buckets (`open=first`, `high=max`, `low=min`, `close=last`,
`volume=sum`). It does not synthesize bars for empty buckets. The last intraday bucket may be
unfinished; pattern analysis marks it provisional and it cannot generate an actionable signal.

## 6. Data acquisition

### 6.1 Upstox mode (`DATA_SOURCE=upstox`)

- Daily: `GET /v3/historical-candle/{key}/days/1/{to}/{from}` (10 years in one request where
  allowed) + current-day `days/1` intraday candle when available.
- Intraday 5m: `minutes/5` historical (30 days) + `intraday/minutes/5` current session.
- Intraday 1m: `minutes/1` historical (5 days) + `intraday/minutes/1`.
- Instrument keys come from the existing resolver, extended by a cached NSE instrument master for
  scanner symbols. Timestamps are IST (`+05:30`) and converted to UTC.
- Rate limit: 50 req/s. The service batches/caches and scans with bounded concurrency (3 workers).

### 6.2 Non-Upstox mode / fallback

Uses the existing `ml.src.ingest.download_ohlcv` (yfinance, policy-controlled Yahoo fallback) with:

- `period=10y, interval=1d` for daily,
- `period=1mo, interval=5m` for intraday,
- `period=5d, interval=1m` for execution.

The same policy (`APP_ENV`, `DATA_SOURCE`, `allow_fallback`) is respected; the analysis layer does
not weaken it. Response metadata records the actual source and fallback note.

### 6.3 Caching and freshness

| Dataset | TTL | Cache key |
|---|---|---|
| Daily | 6 hours | `(source, ticker, daily)` |
| 5m | 60 seconds | `(source, ticker, 5m)` |
| 1m | 15 seconds | `(source, ticker, 1m)` |
| NIFTY universe | 24 hours | `nifty50` |
| NSE instrument master | 24 hours | `nse_instruments` |
| Analysis result | 30 seconds | `(ticker, provider fingerprint)` |

Metadata in every response: `source`, `fetched_at`, `rows`, `start`, `end`, `stale`, `delayed`
(daily data is end-of-day; intraday is delayed by provider terms). Cached data is explicitly labelled
`cache_hit=true`.

## 7. Decision gating

```
data_quality gate ──► NO TRADE
        │
        ▼
long-term gate (1D + 1W primary; 1Mo/1Y context)
        │  opposite strong trend → block counter-trend entries
        ▼
1H evidence gate (confirmed pattern or trend structure)
        │  provisional only → WAIT
        ▼
30M/15M dependency gate (RS + correlation + alignment)
        │  strong disagreement → WAIT
        ▼
5M setup gate (valid entry/stop/target, RR ≥ 1.5)
        │  none → NO TRADE
        ▼
1m execution gate (confirm or delay; never override)
        │
        ▼
BUY / SELL / WAIT / NO TRADE
```

Hard rules:

1. No actionable signal when any required dataset is missing/stale.
2. 1m can never flip higher-timeframe bias.
3. RR below the configured minimum → NO TRADE (or WAIT if the level is not yet reached).
4. Conflicting strong trends → WAIT.
5. `confidence` is `null` until a calibration artifact is produced from out-of-sample results;
   `confluence_score` is a transparent rule checklist (0–100), not a probability.

## 8. API surface

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/analysis/{ticker}` | Full nine-timeframe analysis + decision |
| GET | `/api/candles/{ticker}?timeframe=1H&limit=300` | Chart candles + S/R + patterns for one timeframe |
| GET | `/api/scanner?limit=10` | Ranked NIFTY-50 setups + breadth |
| GET | `/api/universe/nifty50` | Current constituents + source/as-of metadata |
| GET | `/api/paper/account` | Paper account + equity summary |
| POST | `/api/paper/account` | Create/reset paper account |
| POST | `/api/paper/orders` | Open a paper trade after risk checks |
| GET | `/api/paper/trades` | Open/closed trades + journal |
| POST | `/api/paper/trades/{id}/close` | Close at a given price |
| POST | `/api/paper/trades/{id}/mark` | Mark to market; auto stop/target |
| GET | `/api/backtest/{ticker}` | Walk-forward backtest results |
| GET | `/api/risk/config` | Active risk limits and status |

Existing endpoints (`/api/predict`, `/api/live/{ticker}`, `/api/health`, `/api/model-metrics`,
`/api/history`) are untouched.

## 9. Database additions

- `paper_accounts` — capital, cash, risk settings, timestamps.
- `paper_trades` — ticker, side, quantity, entry/SL/targets, status, exit, PnL, setup, score.
- `paper_events` — append-only journal (opened, marked, closed, risk rejection).

Tables are created through the existing `Base.metadata.create_all`; no migration is required for
the local SQLite setup. Production should use Alembic.

## 10. Frontend architecture

New navigation sections map to one shared analysis payload:

- Market Overview (existing)
- Multi-Timeframe Analysis — timeframe selector + candlestick/volume chart + S/R/pattern markers
- Candlestick Intelligence — pattern evidence table
- Market Dependency — NIFTY/sector RS, correlation, alignment
- Stock Scanner — ranked lists from `/api/scanner`
- AI Trading Signals — decision card + timeframe matrix + evidence
- Paper Trading — account, order ticket, positions
- Backtesting — configuration + report metrics
- Risk Management — limits + rule status
- Trade History — journal and performance

Data fetching lives in `frontend/src/api/client.ts`; shared analysis state lives in `App.tsx`;
presentational components live under `frontend/src/components/`. Charts use the already-installed
`lightweight-charts`; no new dependency is introduced.

## 11. Failure handling

| Failure | Behaviour |
|---|---|
| Expired Upstox token | HTTP 401 with re-login instruction (existing live convention) |
| Provider 5xx/network | HTTP 502, analysis unavailable, no stale data passed off as live |
| Too few candles | Per-timeframe `insufficient_data`; decision NO TRADE |
| Missing NIFTY benchmark | Dependency `unavailable`; decision NO TRADE if dependency is required |
| Universe fetch failure | `/api/scanner` returns 503 with source error; no hardcoded “current” list |
| Invalid ticker | HTTP 400 with supported format |
| Paper risk breach | HTTP 422/409 with explicit rule violated; no order created |

## 12. Testing strategy

- Pure-function tests for indicators, patterns, aggregation, structure, dependency, setups, decision.
- API tests with mocked data service and mocked provider calls; no network.
- Paper-trading tests against in-memory SQLite.
- Backtest tests on deterministic synthetic OHLCV, including no-lookahead and cost checks.
- Existing suite (`102` tests) must remain green; existing tests are not edited to force passes.
- Frontend validated with `tsc -b && vite build`; no browser automation required for build success.

## 13. Known limitations

- Yearly candles from 10 years of daily data yield only ~10 bars; 1Y analysis uses structure and
  limited indicators, flagged `limited_history`.
- In-sample pattern hit rates are descriptive, not predictive.
- Scanner defaults to a bounded subset for latency; full scans can be run via a script.
- No survivorship-bias-free historical universe.
- No order-book, news, fundamentals or real broker execution.
- Intraday history depends on provider limits (Upstox 1 month for ≤15m intervals; Yahoo 60 days).
