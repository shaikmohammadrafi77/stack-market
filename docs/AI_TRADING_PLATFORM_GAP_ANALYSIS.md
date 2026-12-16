# AI Trading Intelligence Platform - Architecture & Gap Analysis

**Date:** 2026-12-16
**Status:** Phase 1 deliverable (inspection + architecture + gap analysis)
**Owner:** Stock Predictor project
**Rule:** This document describes engineering reality. It makes no profit, accuracy or latency claims.

---

## 1. Scope and constraints

The goal is to evolve the existing Stock Predictor into a professional AI-assisted trading intelligence platform. The following are hard constraints, restated so every later phase can be checked against them:

- Authentic market data only. No fabricated prices, candles, news or statistics.
- No promise of profits, no "100-200% accuracy", no risk-free framing.
- `NO TRADE` is a valid, frequently correct outcome.
- Live order execution stays disabled until broker, exchange and regulatory approvals exist.
- Upstox data is private-use unless a redistribution licence is obtained.
- TradingView content is used only through officially licensed products; no scraping.
- Credentials are never logged, returned by APIs or committed.
- Existing working features are preserved and extended, not rebuilt.
- Nothing is committed or pushed as part of this work.

---

## 2. Current repository inventory

```
stock-predictor/
  backend/                 FastAPI service, SQLAlchemy, pytest suite
    app/
      api/                 routes.py, schemas.py
      core/                config.py, database.py, logging.py
      services/
        analysis/           engine, decision, setups, patterns, indicators,
                            structure, trend, dependency, paper, backtest,
                            scanner, universe, market_data, timeframes, service
        providers/          upstox_provider.py, upstox_websocket.py, upstox_proto/
        live_price_service.py, upstox_stream_manager.py,
        prediction_service.py, metrics_service.py, s3_service.py,
        features.py, db_models.py
      main.py              app wiring, middleware, metrics, exception handlers
    tests/                 ~240 passing tests
  frontend/                React + TypeScript + Vite + lightweight-charts
    src/
      App.tsx, navigation.ts
      api/                 client.ts, useLivePrice.ts
      components/          Dashboard, charts, scanner, risk, paper trading,
                            backtesting, timeframe matrix, candle intelligence,
                            dependency, diagnostics, ...
      utils/               analytics, format, quotes, tickers, trading, timezone
  ml/                      ingest, features, train, predict, evaluate, backtest
  docs/                    architecture, runbook, model report, decision log,
                            strategy rules, risk management, trading research
  infra/terraform/         ECS, RDS, S3, IAM, scheduler modules
  scripts/                 local run, training, deploy
```

### 2.1 What already works (verified by code inspection and the existing test suite)

| Capability | Where | Status |
|---|---|---|
| Upstox REST LTP quotes | `upstox_provider.py`, `live_price_service.py` | Working, real data verified |
| Upstox WebSocket LTPC feed | `upstox_websocket.py`, `upstox_stream_manager.py` | Working, real ticks verified |
| Browser WebSocket fan-out | `/api/ws/live` in `routes.py` | Working, one shared upstream connection |
| REST fallback + 2 s cache | `/api/live/{ticker}` | Working |
| Historical OHLCV (9 timeframes) | `/api/candles/{ticker}`, `market_data.py`, `timeframes.py` | Working, real Upstox data verified |
| IST timezone and session handling | `timeframes.py`, `live_price_service.py` | Working |
| Indicators and structure | `analysis/indicators.py`, `structure.py`, `trend.py` | Implemented |
| Candlestick patterns | `analysis/patterns.py` | Implemented |
| Decision / setup engine | `analysis/decision.py`, `setups.py`, `engine.py` | Implemented |
| Benchmark dependency | `analysis/dependency.py` | Implemented |
| Paper trading + risk gates | `analysis/paper.py`, `db_models.py` | Implemented |
| Backtesting with costs | `analysis/backtest.py` | Implemented |
| NIFTY universe + scanner | `analysis/universe.py`, `scanner.py` | Implemented |
| ML prediction pipeline | `ml/src/*` | Implemented |
| AWS Terraform baseline | `infra/terraform` | Partial |

### 2.2 Frontend views that already exist

Dashboard, Market Overview, Watchlist, Multi-Timeframe Matrix, Candle Intelligence, Market Dependency, Stock Scanner, Trading Signals, Stock Analysis, AI Predictions, Backtesting, Risk Management, Paper Trading, Trade History, Settings - plus the live diagnostics panel added with the WebSocket work.

---

## 3. Current data flows

```
REST live:
  Browser -> GET /api/live/{ticker} -> LivePriceService (2 s cache)
          -> UpstoxProvider -> Upstox REST LTP

Streaming live:
  Upstox WS -> UpstoxWebSocketClient -> UpstoxStreamManager
            -> /api/ws/live -> useLivePrice (WS first, REST fallback)

Historical / analysis:
  Browser -> /api/candles|/api/analysis|/api/scanner
          -> AnalysisService -> MarketDataService (TTL cache)
          -> Upstox (auto+token) or Yahoo fallback -> timeframes -> engine

Paper trading:
  Browser -> /api/paper/* -> paper service -> risk gates -> SQLite/Postgres
```

---

## 4. Capability matrix against the master specification

Legend: **Done** = exists and tested; **Partial** = exists but incomplete; **Missing** = not built; **Blocked** = requires licence/approval or external decision; **Out of scope** = deliberately not built.

| # | Master requirement | Reality today | Status | Next action |
|---|---|---|---|---|
| 1 | Investor/trader research library | `docs/TRADING_RESEARCH.md` exists as research notes | Partial | Structured, cited knowledge base with source + date fields |
| 2 | Global market intelligence (IN/US/global, sessions, events) | Indian indices and some market helpers | Partial | Session/calendar service, index universe, event data source |
| 3 | Genuine market data engine | Upstox REST + WS, quality basics | Partial | Tick quality metrics, provider health, freshness states |
| 4 | Multi-strategy quantitative engine | Indicators, structure, patterns, decision engine | Partial | Independent strategy modules with per-strategy backtests |
| 5 | Fundamental analysis | Not present | Missing | Data source + financial statement module |
| 6 | Options analytics | Protobuf carries greeks; no option chain service | Missing | Licensed option-chain source, IV/greeks engine |
| 7 | AI news intelligence | Not present | Missing | Licensed news API, dedupe, classification, verification |
| 8 | Multi-agent AI architecture | Deterministic analysis engine only | Missing | Agent contracts, orchestrator, LLM explanation layer |
| 9 | Selective high-precision signal engine | Decision engine with NO TRADE | Partial | Signal lifecycle state machine + persistence + dedupe |
| 10 | Professional trade analysis (entry/stop/targets/RR/size) | Setups and risk sizing exist | Partial | Unified trade-candidate schema |
| 11 | Risk management engine | Paper-trading risk gates | Partial | Portfolio-level limits, kill switch, gap/expiry risk |
| 12 | Backtesting and validation | Backtest module with costs | Partial | OOS/walk-forward reports, regime breakdown, benchmarks |
| 13 | Professional dashboard (18 sections) | 15 working views | Partial | Add Global, News, Calendar, Options, Research, Subscription, System Health |
| 14 | Continuous 24/7 monitoring | None (request-driven only) | Missing | Background scheduler, persistent state, alert dedupe |
| 15 | TradingView integration | None | Blocked | Requires written licence / approved product |
| 16 | Upstox broker adapter | Market data only | Blocked for execution | Customer OAuth, order adapter, keep execution disabled |
| 17 | Security (auth, RBAC, isolation, encryption) | None beyond CORS | Missing | Auth + RBAC + tenant isolation before any multi-user feature |
| 18 | Subscription/account | None | Missing | Deferred until security and licensing exist |
| 19 | Testing breadth | 240 backend tests, frontend build | Partial | Add security, isolation, recovery, strategy tests |
| 20 | Real-time price sync + instant triggers | WS streaming + 5 s REST fallback | Partial | Tick quality, event-driven signal evaluation, latency report |
| 21 | Latency measurement (avg/median/p95/p99/max) | Ad-hoc measurements only | Partial | Latency tracker with percentile summary (this phase) |

---

## 5. Target architecture

```
                    +-------------------------------+
                    |        Data sources           |
                    |  Upstox REST/WS (licensed)    |
                    |  News API (licensed)          |
                    |  Fundamentals / options data |
                    +---------------+---------------+
                                    |
                    +---------------v---------------+
                    |  Ingestion + quality layer    |
                    |  normalize, dedupe, order,    |
                    |  gap/stale detection, clock   |
                    |  skew, provider health        |
                    +---------------+---------------+
                                    |
          +-------------------------+-------------------------+
          |                         |                         |
+---------v---------+     +---------v---------+     +---------v---------+
|  Market state     |     |  News/event state |     |  Historical store |
|  ticks, candles   |     |  verified items   |     |  OHLCV, cache     |
+---------+---------+     +---------+---------+     +---------+---------+
          |                         |                         |
          +-------------------------+-------------------------+
                                    |
                    +---------------v---------------+
                    |  Deterministic strategy layer |
                    |  indicators, structure,       |
                    |  setups, risk math, sizing   |
                    +---------------+---------------+
                                    |
                    +---------------v---------------+
                    |  Agent orchestration layer    |
                    |  structured evidence bundles  |
                    |  LLM synthesis + explanation  |
                    +---------------+---------------+
                                    |
                    +---------------v---------------+
                    |  Validation gates             |
                    |  data, strategy, risk manager |
                    |  (rejection is final)         |
                    +---------------+---------------+
                                    |
                    +---------------v---------------+
                    |  Signal lifecycle + audit     |
                    |  MONITORING .. EXPIRED        |
                    +---------------+---------------+
                                    |
                    +---------------v---------------+
                    |  API / WebSocket / UI         |
                    +-------------------------------+
```

### 5.1 Design rules

1. **Deterministic core, language-model shell.** Indicators, price levels, position sizing and risk limits are computed in Python. An LLM may summarize and explain; it may not invent numbers or override a risk rejection.
2. **Evidence bundles.** Every agent returns a typed record: inputs, computed facts, sources, confidence *basis* (never an invented percentage), and a verdict.
3. **Fail closed.** Missing, stale or conflicting data yields `NO TRADE`, not a guess.
4. **One market-data owner.** The backend owns the upstream connections; browser clients subscribe to the backend.
5. **Event-driven signals.** A new valid tick evaluates active setups immediately; polling is only a fallback.
6. **Everything auditable.** Signals, rejections, orders (paper) and configuration changes are persisted with timestamps and reasons.

---

## 6. Multi-agent architecture (proposed contracts)

```
AgentResult {
  agent: str
  verdict: "support" | "oppose" | "neutral" | "unavailable"
  facts: list[Fact]          # deterministic, numeric, sourced
  evidence: list[Citation]   # source, url, published_at
  blockers: list[str]
  explanation: str          # LLM text, never a number source
  generated_at: str
}
```

| Agent | Deterministic inputs | May reject? |
|---|---|---|
| Global Market Analyst | index/session data, FX, commodities | No (context) |
| Indian Market Analyst | NIFTY, BANKNIFTY, SENSEX, breadth | No (context) |
| US Market Analyst | S&P 500, NASDAQ, DJI, RUT, VIX, yields | No (context) |
| Technical Analyst | indicators, structure, patterns, volume | No |
| Fundamental Analyst | statements, valuation | No |
| News Intelligence Analyst | classified, deduplicated news | No |
| Options Analyst | chain, OI, IV, greeks, spread | No |
| Quantitative Research Agent | factor/statistical evidence | No |
| Risk Manager Agent | position size, drawdown, exposure limits | **Yes** |
| Strategy Validation Agent | OOS performance, regime fit, data quality | **Yes** |
| Final Decision Agent | aggregates all of the above | Cannot override a rejection |

The Final Decision Agent produces one of: `MONITORING`, `SETUP FORMING`, `CONFIRMATION REQUIRED`, `TRADE CANDIDATE`, `NO TRADE`, `INVALIDATED`, `EXPIRED`.

---

## 7. Selective signal engine

A candidate must pass every gate in order; the first failure ends evaluation with a documented reason.

1. Data authentic, fresh, complete, market open.
2. Market structure is clear (no conflicting higher-timeframe regime).
3. Technical confirmation per the configured strategy.
4. Volume and liquidity confirmation.
5. News/event-risk assessment (blocked around high-impact events when configured).
6. Options contract validation when the instrument is an option.
7. Risk/reward above the configured threshold.
8. Strategy has out-of-sample evidence.
9. Risk Manager approval.
10. Strategy Validation approval.

There is no daily quota. Zero candidates is normal.

---

## 8. Data licensing and compliance

| Item | Constraint | Implication |
|---|---|---|
| Upstox market data | Private use unless licensed | Do not redistribute to customers; display only in the owner's deployment until a licence exists |
| Upstox broker API | Requires registered app, customer-level OAuth | One customer token per user; no shared personal token |
| TradingView charting / datafeed / broker | Requires written licence | No implementation until approved; no scraping |
| News | Source-specific terms | Use licensed APIs, store source + URL + timestamp |
| Investor research | Copyright | Cite sources, do not reproduce copyrighted text at length |

No referral or broker compensation will be activated without written approval.

---

## 9. Security architecture (required before multi-user work)

- Authentication (session or OIDC) and role-based access: owner, analyst, viewer, service.
- Tenant isolation: every customer-owned row carries `customer_id`; queries are scoped at the repository layer.
- Secrets: AWS Secrets Manager / SSM, never `.env` in production, never logs.
- Token storage: encrypted at rest, short-lived where possible, per customer.
- API validation: typed request/response models, size limits, rate limits.
- Audit log: who did what, when, with what outcome.
- Orders: idempotency keys, explicit confirmation, kill switch, execution disabled by default.

None of this exists yet, so it is a prerequisite for the Subscription/Account section.

---

## 10. Observability and continuous monitoring

Target components: background scheduler with persistent job state, market-session calendar, provider health, tick-quality counters, alert deduplication, structured logs, `/metrics`, and a System Health dashboard section. Market status must distinguish `open`, `closed`, `pre-market`, `post-market`, `holiday`, `data unavailable`.

---

## 11. Testing strategy

- Unit: indicators, risk math, tick quality, latency percentiles, state machines.
- Integration: FastAPI routes with mocked providers; WebSocket fan-out; paper-trading flows.
- Data quality: duplicates, out-of-order, gaps, stale, invalid values, timezone boundaries.
- Strategy validation: look-ahead protection, OOS splits, costs.
- Security: authz, tenant isolation, secret redaction.
- Recovery: provider disconnect, reconnect backoff, DB failure.
- Frontend: production build (no unit-test framework exists yet).
- Live verification: only with genuine data and only when explicitly permitted.

No test result is reported unless it was executed.

---

## 12. Phased roadmap and acceptance criteria

### Phase 1 - Inspection + architecture (this document)
Acceptance: repository inventory, gap matrix, target architecture, licensing and security constraints documented.

### Phase 2 - Authentic market-data and news foundation
- Tick quality: duplicate, out-of-order, gap, stale, invalid detection.
- Latency tracker with avg/median/p95/p99/max.
- Market session/calendar service for IN and US markets.
- News schema + licensed provider adapter (no fabricated news).
- Acceptance: unit tests for every quality path; no fabricated data; status exposed via API.

### Phase 3 - Investor research and strategy modules
- Cited investor knowledge base (source, date, philosophy, risk lessons).
- Strategy modules: trend, momentum, mean reversion, breakout, volatility regime.
- Per-strategy backtests with costs and regime breakdown.
- Acceptance: every claim cited; every strategy independently testable.

### Phase 4 - Multi-agent analysis and selective signals
- Agent contracts and orchestrator.
- Signal lifecycle persistence with unique IDs and deduplication.
- LLM explanation layer behind an interface (provider optional, disabled without a key).
- Acceptance: risk rejection cannot be overridden; conflicting evidence yields NO TRADE.

### Phase 5 - Risk and validation
- Portfolio limits, daily loss, drawdown, exposure, consecutive-loss protection, kill switch.
- OOS/walk-forward validation gates.
- Acceptance: tests prove limits and rejections.

### Phase 6 - Professional dashboard
- Global overview, news (positive/negative), calendar, options analytics, research library, system health, subscription placeholder.
- Acceptance: every navigation item renders real data or an explicit unavailable state.

### Phase 7 - Backtesting and paper-trading validation
- Full metrics suite, benchmarks, regime tables, paper-trading audit.
- Acceptance: reproducible reports.

### Phase 8 - Approved integrations
- TradingView and Upstox broker adapters only after written approval.
- Acceptance: execution still disabled by default.

---

## 13. Explicit non-goals

- Guaranteed returns, "100% accuracy", risk-free trading.
- Scraping TradingView or any broker website.
- Redistributing Upstox data without a licence.
- Using an LLM to compute prices, indicators, risk or position size.
- Showing stale prices as LIVE.
- Generating a signal when data is incomplete or conflicting.
- Real order execution during development.

---

## 14. Decisions needed from the project owner

1. Which licensed news provider (and budget)?
2. Which fundamentals provider?
3. Which options data source?
4. Which LLM provider (or keep the explanation layer disabled)?
5. Deployment target and customer model (single user vs SaaS)?
6. Whether TradingView and broker licensing processes are being pursued.

Until these are decided, the platform can still be built for the owner's single-user deployment with Upstox data.

---

## 15. Honest status summary

The project is a strong single-user analytics and paper-trading application with real Upstox market data, nine timeframes, a multi-timeframe decision engine, backtesting and risk gates. It is **not** yet a commercial multi-agent trading platform: there is no news intelligence, fundamentals, options chain, authentication/RBAC, persistent 24/7 monitoring, or licensed broker execution. The largest technical gaps are data breadth (news/fundamentals/options), multi-agent orchestration, security/multi-tenancy, and continuous monitoring. The largest non-technical gaps are data redistribution licences and broker/TradingView approvals.
