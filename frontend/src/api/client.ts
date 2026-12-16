export type PredictionPoint = {
  timestamp: string;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  close: number;
  volume?: number | null;
};

export type PredictionResponse = {
  ticker: string;
  horizon_minutes: number;
  generated_at: string;
  last_close: number;
  predicted_close: number;
  predicted_change_pct: number;
  currency?: string | null;
  model_name: string;
  model_source: string;
  data_source: string;
  data_source_note?: string | null;
  validated: boolean;
  disclaimer: string;
  recent_prices: PredictionPoint[];
};

export type HealthResponse = {
  status: string;
  env: string;
  time_utc: string;
  database_configured: boolean;
  s3_bucket: string;
  s3_model_enabled: boolean;
};

export type PredictionHistoryItem = {
  id: number;
  ticker: string;
  horizon_minutes: number;
  last_close: number;
  predicted_close: number;
  predicted_change_pct: number;
  model_name: string;
  created_at?: string | null;
};

export type PredictionHistoryResponse = {
  items: PredictionHistoryItem[];
  count: number;
};

export type LivePriceResponse = {
  ticker: string;
  ltp: number;
  previous_close: number | null;
  change: number | null;
  change_percent: number | null;
  timestamp_utc: string;
  timestamp_ist: string;
  source: string;
  market_open: boolean;
  currency: string;
};

export type ModelMetricsResponse = {
  available: boolean;
  source_path: string;
  metrics?: {
    model_name?: string;
    baseline_name?: string;
    rows_trainable?: number;
    walk_forward_splits?: number;
    average?: {
      mae?: number;
      rmse?: number;
      mape?: number;
      directional_accuracy?: number;
      baseline_mae?: number;
      baseline_rmse?: number;
      baseline_mape?: number;
      beats_baseline_mae?: boolean;
      beats_baseline_rmse?: boolean;
      beats_baseline_mape?: boolean;
    };
    data_window?: {
      start_utc?: string;
      end_utc?: string;
      source?: string;
    };
    [key: string]: unknown;
  } | null;
  message?: string | null;
};

export type TimeframeKey = "1Y" | "1MO" | "1W" | "1D" | "1H" | "30M" | "15M" | "5M" | "1MIN";

export type DataQualityEntry = {
  rows: number;
  minimum?: number;
  start?: string | null;
  end?: string | null;
  last_candle_timestamp?: string | null;
  last_data_timestamp?: string | null;
  label_method?: string | null;
  age_minutes?: number | null;
  stale?: boolean;
  stale_after_minutes?: number | null;
  status: string;
  freshness?: "LIVE" | "DELAYED" | "STALE" | "INCOMPLETE" | "UNAVAILABLE" | string;
  reason?: string | null;
  source?: string | null;
  fetched_at?: string | null;
  market_open?: boolean;
  benchmark_ticker?: string;
};

export type DataQuality = {
  ok: boolean;
  market_open: boolean;
  checked_at: string;
  issues: string[];
  timeframes: Record<string, DataQualityEntry>;
  require_benchmark: boolean;
  benchmark_ticker?: string | null;
  benchmark_note?: string | null;
  provider_errors?: Record<string, string>;
};

export type StructureState = {
  trend: string;
  label: string;
  higher_highs: boolean;
  higher_lows: boolean;
  lower_highs: boolean;
  lower_lows: boolean;
  swings?: number;
};

export type PriceLevel = {
  price: number;
  touches: number;
  kind?: string;
  distance_pct?: number | null;
};

export type TimeframeIndicators = {
  sma50?: number | null;
  sma200?: number | null;
  ema20?: number | null;
  ema50?: number | null;
  rsi14?: number | null;
  macd_histogram?: number | null;
  adx14?: number | null;
  plus_di?: number | null;
  minus_di?: number | null;
  atr14?: number | null;
  average_volume20?: number | null;
  annualized_volatility?: number | null;
};

export type TimeframeAnalysis = {
  key?: string;
  label?: string;
  status: string;
  regime?: string | null;
  score?: number | null;
  rows?: number;
  minimum_rows?: number;
  close?: number | null;
  limited_history?: boolean;
  indicators?: TimeframeIndicators;
  structure?: StructureState;
  levels?: PriceLevel[];
  components?: Array<{ rule: string; points: number; met: boolean | null }>;
  reason?: string;
  freshness?: string | null;
  last_candle_timestamp?: string | null;
  last_data_timestamp?: string | null;
  age_minutes?: number | null;
  source?: string | null;
};

export type ObservableFacts = {
  open: number;
  high: number;
  low: number;
  close: number;
  candle_range: number;
  body_size: number;
  upper_wick: number;
  lower_wick: number;
  body_to_range: number;
  upper_shadow_pct: number;
  lower_shadow_pct: number;
  volume: number;
  relative_volume?: number | null;
  atr14?: number | null;
  rsi14?: number | null;
  macd_histogram?: number | null;
  prior_trend: string;
  nearest_support?: number | null;
  nearest_resistance?: number | null;
  nearest_support_distance?: number | null;
  nearest_resistance_distance?: number | null;
  summary: string;
};

export type PressureInference = {
  bias: "buying_pressure_inferred" | "selling_pressure_inferred" | "indecision_or_balance" | string;
  statement: string;
  is_inference: boolean;
  confidence_note: string;
};

export type LatestCandleAnalysis = {
  index: number;
  timestamp: string;
  provisional: boolean;
  observable_facts: ObservableFacts;
  pressure_inference: PressureInference;
};

export type CandlePattern = {
  index: number;
  timestamp: string;
  name: string;
  pattern_type: string;
  direction: string;
  candle_count: number;
  body_to_range: number;
  upper_shadow_pct: number;
  lower_shadow_pct: number;
  prior_trend: string;
  trend_context_ok: boolean;
  near_support: boolean;
  near_resistance: boolean;
  context_ok: boolean;
  volume_ratio?: number | null;
  volume_confirmed: boolean;
  momentum_confirmed: boolean;
  confirmation_status: "confirmed" | "unconfirmed" | "provisional";
  confirmation_price: number;
  description: string;
  observable_facts?: ObservableFacts;
  pressure_inference?: PressureInference;
};

export type PatternStatistic = {
  name: string;
  direction: string;
  sample_size: number;
  directional_hit_rate: number | null;
  mean_forward_return_pct: number | null;
  horizon_bars: number;
  in_sample: boolean;
};

export type LongTermAnalysis = {
  timeframes: Record<string, TimeframeAnalysis>;
  overall: {
    status: string;
    score: number | null;
    regime: string | null;
    alignment?: number;
    available_timeframes?: number;
    bullish_timeframes?: number;
    bearish_timeframes?: number;
  };
};

export type HourlyAnalysis = TimeframeAnalysis & {
  patterns?: CandlePattern[];
  pattern_statistics?: PatternStatistic[];
  recent_patterns?: CandlePattern[];
};

export type DependencyEntry = {
  available: boolean;
  timeframe?: string;
  reason?: string;
  bars_aligned?: number;
  correlation?: number | null;
  correlation_strength?: string;
  beta?: number | null;
  relative_strength_pct?: number | null;
  relative_label?: string;
  volume_ratio?: number | null;
  volume_expanding?: boolean;
  price_volume_divergence?: string | null;
  stock_bias?: string;
  benchmark_bias?: string;
  trend_aligned?: boolean;
  trend_aligned_timeframes?: number;
  average_correlation?: number | null;
  interpretation?: string;
};

export type MarketDependency = {
  timeframes: Record<string, DependencyEntry>;
  overall: DependencyEntry;
  breadth?: Record<string, unknown> | null;
  sector_name?: string | null;
  note: string;
};

export type TradingSetup = {
  setup_type: string;
  direction: "long" | "short";
  entry: number;
  entry_zone: [number, number];
  stop_loss: number;
  target_1: number;
  target_2: number;
  risk_per_share: number;
  risk_reward: number;
  atr14: number;
  volume_ratio?: number | null;
  rsi14?: number | null;
  momentum_confirmed: boolean;
  higher_timeframe_bias: string;
  setup_quality: number;
  setup_quality_label: string;
  reasons: string[];
  invalidation: string;
  expires_at: string;
  bar_status: string;
  nearest_obstacle?: number | null;
  distance_to_obstacle_pct?: number | null;
};

export type SetupBundle = {
  available: boolean;
  setups?: TradingSetup[];
  best?: TradingSetup | null;
  reason?: string;
  higher_timeframe_bias?: string;
  context?: {
    atr14?: number;
    volume_ratio?: number | null;
    rsi14?: number | null;
    support?: number | null;
    resistance?: number | null;
  };
};

export type ExecutionView = {
  status: string;
  bias?: "bullish" | "bearish" | "neutral" | null;
  score?: number;
  detail: string;
  rows?: number;
  ema9?: number | null;
  ema21?: number | null;
  macd_histogram?: number | null;
  rsi14?: number | null;
  last_close?: number | null;
};

export type DecisionGate = {
  gate: string;
  status: "passed" | "failed" | "waived";
  detail: string;
  score?: number | null;
};

export type DecisionLevels = {
  entry: number;
  entry_zone: [number, number];
  stop_loss: number;
  target_1: number;
  target_2: number;
  risk_reward: number;
  risk_per_share: number;
  atr14?: number | null;
};

export type TradingDecision = {
  ticker: string;
  decision: "BUY" | "SELL" | "WAIT" | "NO TRADE";
  direction: "long" | "short" | null;
  confidence: number | null;
  confidence_status: string;
  confidence_note: string;
  confluence_score: number;
  score_components: Record<string, number>;
  gates: DecisionGate[];
  reasons_for: string[];
  reasons_against: string[];
  price: number | null;
  levels: DecisionLevels | null;
  invalidation: string | null;
  expires_at: string | null;
  setup?: TradingSetup;
  wait_trigger?: string;
  data_quality: DataQuality;
  rule_based: boolean;
  disclaimer: string;
};

export type AnalysisResponse = {
  ticker: string;
  generated_at: string;
  price: number | null;
  market_open: boolean;
  source: {
    provider?: string;
    daily?: string | null;
    daily_note?: string | null;
    delayed?: boolean;
    errors?: Record<string, string>;
    cache?: Record<string, unknown>;
  };
  data_quality: DataQuality;
  decision: TradingDecision;
  benchmark?: { ticker?: string | null; note?: string | null };
  timeframes: Record<string, TimeframeAnalysis & { label: string; responsibility: string }>;
  long_term: LongTermAnalysis;
  hourly: HourlyAnalysis;
  dependency: MarketDependency;
  setups: SetupBundle;
  execution: ExecutionView;
  market?: {
    market_open: boolean;
    ist_time: string;
    utc_time: string;
    session: string;
    session_hours_ist: string;
  };
  cache_hit?: boolean;
  disclaimer: string;
};

export type Candle = {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  completed?: boolean;
};

export type CandlesResponse = {  ticker: string;
  timeframe: TimeframeKey;
  label: string;
  responsibility: string;
  rows: number;
  latest_candle_time?: string;
  completed_rows?: number;
  forming_rows?: number;
  timezone?: string;
  candles: Candle[];
  levels: {
    levels: PriceLevel[];
    supports: number[];
    resistances: number[];
  };
  patterns: CandlePattern[];
  latest_candle?: LatestCandleAnalysis | null;
  market: {
    market_open: boolean;
    ist_time: string;
    session: string;
  };
  source: Record<string, unknown>;
};

export type DataQualityStatus = "LIVE" | "DELAYED" | "STALE" | "INCOMPLETE" | "UNAVAILABLE";

export type ValidationQuality = {
  status: DataQualityStatus;
  timeframe: string;
  provider: string;
  exchange: string;
  instrument?: string | null;
  provider_timestamp?: string | null;
  backend_receipt_timestamp: string;
  assessment_timestamp: string;
  age_minutes?: number | null;
  rows: number;
  issues: string[];
  possible_missing_sessions: string[];
  null_ohlc_rows: number;
  duplicate_timestamps: number;
  future_rows: number;
  market_open?: boolean | null;
  last_completed_candle?: { timestamp: string; close: number } | null;
  forming_candle?: { timestamp: string; close: number; note: string } | null;
  data_freshness_note?: string;
};

export type ValidationRegime = {
  status: string;
  timeframe: string;
  data_timestamp?: string | null;
  adx?: number | null;
  plus_di?: number | null;
  minus_di?: number | null;
  ema200?: number | null;
  ema200_slope_pct?: number | null;
  ema200_direction?: string | null;
  regime?: string | null;
  regime_label?: string | null;
  regime_reason?: string | null;
  trend_direction?: string | null;
  macro_regime: { status: string; reason: string };
  reflexivity: { status: string; reason: string };
};

export type ValidationEngineState = { status: string; reason: string };

export type ValidationPositionSizing = {
  available: boolean;
  quantity?: number;
  lots?: number;
  lot_size?: number;
  risk_amount?: number;
  risk_per_unit?: number;
  estimated_max_loss?: number;
  notional?: number;
  charges_estimate?: number;
  reasons?: string[];
  notes?: string[];
};

export type ValidationDecision = {
  ticker: string;
  timeframe: string;
  instrument_type: string;
  regime: ValidationRegime;
  data_quality_status: DataQualityStatus;
  engines: Record<string, ValidationEngineState>;
  long_votes: string[];
  short_votes: string[];
  unverifiable_engines: string[];
  long_vote_count: number;
  short_vote_count: number;
  direction: "long" | "short" | null;
  decision: string;
  reasons: string[];
  reward_to_risk?: {
    available?: boolean;
    accepted?: boolean;
    display?: string;
    risk?: number;
    reward?: number;
    target?: number;
    stop?: number;
    reasons?: string[];
  } | null;
  position_sizing?: ValidationPositionSizing | null;
  stop_plan?: {
    available?: boolean;
    effective_stop?: number;
    initial_stop?: number;
    risk_per_unit?: number;
    target?: number | null;
    atr_multiplier?: number;
    time_stop?: { triggered: boolean; rule: string };
    pyramiding?: { allowed: boolean; averaging_down: boolean };
  } | null;
  risk?: {
    available?: boolean;
    equity?: number;
    open_risk?: number;
    open_risk_pct?: number;
    proposed_risk?: number;
    remaining_capacity?: number;
    remaining_capacity_pct?: number;
    accepted?: boolean;
    reasons: string[];
  } | null;
  confidence: number | null;
  confidence_status: string;
  note: string;
};

export type ValidationTimeframeRow = {
  timeframe: string;
  label: string;
  status: string;
  reason?: string;
  independent_direction?: string;
  structure_label?: string;
  regime?: string | null;
  adx?: number | null;
  plus_di?: number | null;
  minus_di?: number | null;
  ema200?: number | null;
  ema200_slope_pct?: number | null;
  trend_direction?: string | null;
  data_timestamp?: string | null;
  engines?: Record<string, unknown>;
};

export type ValidationResponse = {
  ticker: string;
  timeframe: TimeframeKey;
  instrument_type: string;
  generated_at: string;
  source: Record<string, unknown>;
  market: { market_open: boolean; ist_time: string; session: string };
  data_quality: ValidationQuality;
  regime: ValidationRegime;
  multi_timeframe: {
    timeframes: Record<string, ValidationTimeframeRow>;
    decision_timeframe: string;
    note: string;
  };
  decision: ValidationDecision;
  backtest: {
    available: boolean;
    reason?: string;
    label?: string;
    period?: { start: string; end: string; bars: number };
    metrics?: Record<string, unknown>;
    by_engine?: Record<string, { trades: number; win_rate: number | null; expectancy_r: number | null; total_pnl: number }>;
    by_regime?: Record<string, { trades: number; win_rate: number | null; expectancy_r: number | null; total_pnl: number }>;
    limitations?: string[];
  };
  risk_parity: { available: boolean; reasons: string[]; implementation?: string };
  limits: {
    max_concurrent_risk_pct: number;
    max_risk_per_trade_pct: number;
    minimum_reward_to_risk: number;
    real_money_execution: boolean;
  };
  disclaimer: string;
};

export type ForecastResponse = {
  status: "ok" | "unavailable";
  symbol: string;
  horizon_minutes: number;
  generated_at: string;
  direction?: "bullish" | "bearish" | "neutral" | null;
  score?: number | null;
  score_note?: string;
  base_close?: number | null;
  expected_range?: { low?: number | null; high?: number | null; width?: number | null; method?: string };
  bullish_scenario?: { reference_level?: number | null; description?: string };
  bearish_scenario?: { reference_level?: number | null; description?: string };
  supporting_evidence?: Array<{ factor: string; observation: string; vote: string }>;
  opposing_evidence?: Array<{ factor: string; observation: string; vote: string }>;
  mixed_evidence?: Array<{ factor: string; observation: string; vote: string }>;
  invalidation?: string;
  confidence: number | null;
  confidence_status: string;
  confidence_note?: string;
  indicators?: Record<string, number | null>;
  news_context?: { high_impact_count?: number; items?: NewsItem[]; effect?: string; note?: string };
  reason?: string;
  limitations?: string[];
};

export type NewsItem = {
  id: string;
  headline: string;
  summary?: string;
  source: string;
  url: string;
  published_at: string;
  is_breaking: boolean;
  age_minutes?: number;
  sentiment: "positive" | "negative" | "neutral";
  impact: "high" | "medium" | "low";
  market: string;
  matched_terms?: Record<string, string[]>;
};

export type NewsResponse = {
  status: "OK" | "PARTIAL" | "UNAVAILABLE";
  items: NewsItem[];
  sources?: string[];
  fetched_at?: string;
  errors?: string[];
  reason?: string;
  counts?: { positive: number; negative: number; neutral: number; high_impact: number };
  note?: string;
};

export type AgentAlert = {
  id: number;
  ticker: string;
  alert_type: string;
  timeframe: string;
  direction: string | null;
  status: string;
  severity: string;
  price: number | null;
  entry: number | null;
  stop_loss: number | null;
  target_1: number | null;
  target_2: number | null;
  risk_reward: number | null;
  quantity: number | null;
  max_loss: number | null;
  reason: string;
  dedupe_key: string;
  outcome: string | null;
  outcome_price: number | null;
  created_at: string;
  outcome_at: string | null;
};

export type DeskAlertCandidate = {
  alert_type: string;
  reason: string;
  exchange?: string;
  instrument?: string;
  price?: number | null;
  timeframe?: string;
  direction?: string | null;
  entry?: number | null;
  entry_zone?: [number, number] | null;
  stop_loss?: number | null;
  target_1?: number | null;
  target_2?: number | null;
  risk_reward?: number | null;
  estimated_max_loss?: number | null;
  dedupe_key?: string;
  higher_timeframe_evidence?: string[];
  intraday_evidence?: string[];
  execution_evidence?: Record<string, unknown>;
  invalidation?: string | null;
};

export type AssistantAnnotation = {
  type: string;
  label?: string;
  price?: number;
  entry?: number;
  entry_zone?: [number, number] | null;
  stop?: number;
  target_1?: number;
  target_2?: number;
  low?: number;
  high?: number;
  strategy?: string | null;
};

export type AssistantResponse = {
  intent: string;
  answer: string;
  facts: string[];
  annotations: AssistantAnnotation[];
  unavailable: string[];
  grounded_on: Record<string, unknown>;
  disclaimer: string;
};

export type AgentPlan = {
  status: "WATCH" | "CONFIRMED" | "NO_TRADE";
  label: string;
  direction: "long" | "short" | null;
  bias_source: string;
  strategy?: string | null;
  not_a_signal: boolean;
  entry?: number | null;
  entry_zone?: [number | null, number | null] | null;
  trigger_level?: number | null;
  stop_loss?: number | null;
  target_1?: number | null;
  target_2?: number | null;
  risk_reward_t1?: number | null;
  risk_reward_t2?: number | null;
  position_sizing?: ValidationPositionSizing | null;
  missing_conditions: string[];
  confirmation_conditions?: string[];
  invalidation?: string | null;
  current_price?: number | null;
  distance_to_trigger_pct?: number | null;
  principles?: Array<{ trader: string; principle: string; applied_to: string }>;
  note: string;
};

export type DeskResponse = {
  ticker: string;
  timeframe: TimeframeKey;
  generated_at: string;
  instrument_type?: string | null;
  market?: { market_open: boolean; ist_time: string; session: string };
  source?: Record<string, unknown>;
  last_candle_price: {
    price: number | null;
    timestamp: string | null;
    provider: string | null;
    exchange: string | null;
    freshness: string | null;
    is_live_tick: boolean;
    note: string;
  };
  data_quality: ValidationQuality;
  analysis: AnalysisResponse;
  candles: CandlesResponse;
  validation: ValidationResponse;
  forecast: ForecastResponse;
  news: NewsResponse;
  agents: {
    higher_timeframe?: Record<string, unknown>;
    intraday?: Record<string, unknown>;
    execution?: Record<string, unknown>;
    confluence?: {
      final_state?: string;
      alignment?: string;
      summary?: string;
      one_minute_can_override?: boolean;
      timeframe_relationship?: Record<string, unknown>;
    };
  };
  alerts: DeskAlertCandidate[];
  agent_plan: AgentPlan;
  traps: Array<{
    trap_type: string;
    timestamp: string;
    price_level: number | null;
    what_happened: string;
    evidence: string[];
    volume_sufficient: boolean;
    reversal_confirmed: boolean;
    invalidation: string;
  }>;
  risk: {
    equity: number;
    risk_per_trade_pct: number;
    max_concurrent_risk_pct: number;
    live_order_execution: boolean;
    note: string;
  };
  alerts_persisted?: {
    created: number;
    updated: number;
    unchanged: number;
    items: AgentAlert[];
    note: string;
  };
  paper?: { account: PaperAccountState; performance: PaperPerformance };
  disclaimer: string;
};

export type ScannerItem = {
  symbol: string;
  ticker: string;
  name: string;
  industry: string;
  price: number | null;
  decision: string;
  direction: string | null;
  confluence_score: number | null;
  confidence: number | null;
  confidence_status: string;
  regime_1d: string | null;
  trend_1d: number | null;
  relative_strength: string | null;
  relative_strength_pct: number | null;
  setup_type: string | null;
  risk_reward: number | null;
  volume_ratio: number | null;
  above_ema20: boolean;
  data_quality_ok: boolean;
  reasons: string[];
  blockers: string[];
};

export type ScannerResponse = {
  index: string;
  universe_count: number;
  universe_source: string;
  universe_fetched_at: string;
  as_of_note: string;
  scanned: number;
  requested: number;
  partial: boolean;
  scanned_symbols: string[];
  failures: Array<{ symbol: string; error: string }>;
  breadth: {
    scanned: number;
    above_ema20: number;
    above_ema20_pct: number | null;
    note: string;
  };
  decision_counts: Record<string, number>;
  items: ScannerItem[];
  note: string;
};

export type UniverseResponse = {
  index: string;
  count: number;
  symbols: string[];
  tickers: string[];
  items: Array<{
    symbol: string;
    ticker: string;
    name: string;
    industry: string;
    series: string;
    isin: string;
  }>;
  source: string;
  fetched_at: string;
  as_of: string;
};

export type RiskLimits = {
  risk_per_trade_pct: number;
  max_daily_loss_pct: number;
  max_open_positions: number;
  max_drawdown_pct: number;
  min_risk_reward: number;
  cooldown_minutes: number;
  enforce_session: boolean;
};

export type RiskStatus = {
  trading_allowed: boolean;
  blocked_reasons: string[];
};

export type PaperAccountState = {
  id: number;
  name: string;
  mode: string;
  initial_capital: number;
  cash: number;
  equity: number;
  open_positions: number;
  realized_pnl_today: number;
  daily_loss_pct: number;
  drawdown_pct: number;
  peak_equity: number;
  cooldown_until: string | null;
  risk: RiskLimits;
  risk_status: RiskStatus;
  real_money: boolean;
};

export type PaperTrade = {
  id: number;
  ticker: string;
  side: "long" | "short";
  quantity: number;
  entry_price: number;
  stop_loss: number;
  target_1: number;
  target_2: number | null;
  risk_reward: number;
  setup_type: string | null;
  confluence_score: number | null;
  status: "open" | "closed";
  exit_price: number | null;
  exit_reason: string | null;
  pnl: number | null;
  pnl_pct: number | null;
  notes: string | null;
  opened_at: string;
  closed_at: string | null;
};

export type PaperPerformance = {
  trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  profit_factor: number | null;
  expectancy: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  total_pnl: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  sharpe_trade_level: number | null;
  sortino_trade_level: number | null;
  avg_risk_reward: number | null;
  note: string;
};

export type PaperJournalEntry = {
  id: number;
  event_type: string;
  message: string;
  rule: string | null;
  trade_id: number | null;
  created_at: string;
};

export type PaperAccountResponse = PaperAccountState & {
  performance: PaperPerformance;
  journal: PaperJournalEntry[];
};

export type PaperOrderResponse = {
  trade: PaperTrade;
  account: PaperAccountState;
  real_money: boolean;
  note: string;
};

export type PaperMarkResponse = {
  trade: PaperTrade;
  closed: boolean;
  event: string;
  unrealized_pnl: number;
  account: PaperAccountState;
};

export type PaperTradesResponse = {
  items: PaperTrade[];
  account: PaperAccountState;
};

export type PaperJournalResponse = {
  items: PaperJournalEntry[];
};

export type PaperOrderRequest = {
  ticker: string;
  side: string;
  entry_price: number;
  stop_loss: number;
  target_1: number;
  target_2?: number | null;
  quantity?: number | null;
  setup_type?: string | null;
  confluence_score?: number | null;
  notes?: string | null;
};

export type PaperAccountCreate = {
  initial_capital?: number;
  risk_per_trade_pct?: number;
  max_daily_loss_pct?: number;
  max_open_positions?: number;
  max_drawdown_pct?: number;
  min_risk_reward?: number;
  enforce_session?: boolean;
};

export type RiskConfigResponse = {
  mode: string;
  real_money_execution: boolean;
  limits: RiskLimits;
  status: RiskStatus;
  equity: number;
  drawdown_pct: number;
  daily_loss_pct: number;
  open_positions: number;
  rules: string[];
};

export type BacktestMetrics = {
  initial_capital: number;
  final_equity: number;
  total_return_pct: number | null;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  profit_factor: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  expectancy: number | null;
  avg_trade_return_pct: number | null;
  max_drawdown_pct: number | null;
  sharpe: number | null;
  sortino: number | null;
  exposure_pct: number | null;
  benchmark_return_pct: number | null;
  excess_return_pct: number | null;
};

export type BacktestRun = {
  label: string;
  available: boolean;
  reason?: string;
  period?: { start: string; end: string; bars: number };
  metrics?: BacktestMetrics;
  trades?: Array<Record<string, unknown>>;
  benchmark?: { label: string; return_pct: number | null; final_equity: number; note: string };
  config?: Record<string, unknown>;
};

export type BacktestResponse = {
  ticker: string;
  source: string | null;
  source_note: string | null;
  candles: number;
  period: { start: string; end: string };
  full_sample: BacktestRun;
  chronological_split: {
    available: boolean;
    reason?: string;
    windows?: Record<string, BacktestRun>;
    headline?: string;
    headline_metrics?: BacktestMetrics;
    note?: string;
  };
  walk_forward: {
    available: boolean;
    reason?: string;
    folds?: Array<{
      fold: number;
      train_period: { start: string; end: string };
      test_period: { start: string; end: string };
      selected_params: Record<string, number>;
      train_metrics: BacktestMetrics;
      test_metrics: BacktestMetrics | null;
      test_available: boolean;
    }>;
    aggregate_out_of_sample?: {
      folds_evaluated: number;
      mean_test_return_pct: number | null;
      mean_test_profit_factor: number | null;
      positive_folds: number;
    };
    note?: string;
  };
  costs_note: string;
  limitations: string[];
  config: Record<string, unknown>;
};

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

const API_BASE = (import.meta as any).env?.VITE_API_BASE_URL || "http://localhost:8000";
const REQUEST_TIMEOUT_MS = 25000;
const ANALYSIS_TIMEOUT_MS = 120000;

async function request<T>(
  path: string,
  init?: RequestInit,
  timeoutMs: number = REQUEST_TIMEOUT_MS
): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        if (typeof body?.detail === "string" && body.detail.trim()) {
          detail = body.detail; // use API detail text (e.g. 503 dev-only message)
        }
      } catch {
        // ignore JSON parse errors; keep fallback
      }
      throw new ApiError(res.status, detail);
    }
    return (await res.json()) as T;
  } catch (err: any) {
    if (err?.name === "AbortError") {
      throw new Error("Request timed out while waiting for the server.");
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
}

export const api = {
  getHealth: () => request<HealthResponse>("/api/health"),
  getPrediction: (ticker: string) =>
    request<PredictionResponse>(`/api/predict?ticker=${encodeURIComponent(ticker)}`),
  getModelMetrics: () => request<ModelMetricsResponse>("/api/model-metrics"),
  getLivePrice: (ticker: string) =>
    request<LivePriceResponse>(`/api/live/${encodeURIComponent(ticker)}`),
  getHistory: (ticker?: string, limit = 12) =>
    request<PredictionHistoryResponse>(
      `/api/history?limit=${Math.min(Math.max(limit, 1), 100)}${
        ticker ? `&ticker=${encodeURIComponent(ticker)}` : ""
      }`
    ),

  // -- multi-timeframe research -------------------------------------------
  getAnalysis: (ticker: string, sector?: string | null) =>
    request<AnalysisResponse>(
      `/api/analysis/${encodeURIComponent(ticker)}${sector ? `?sector=${encodeURIComponent(sector)}` : ""}`,
      undefined,
      ANALYSIS_TIMEOUT_MS
    ),
  getCandles: (ticker: string, timeframe: TimeframeKey, limit = 300) =>
    request<CandlesResponse>(
      `/api/candles/${encodeURIComponent(ticker)}?timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`,
      undefined,
      ANALYSIS_TIMEOUT_MS
    ),
  getScanner: (limit = 12, maxSymbols = 12, workers = 3) =>
    request<ScannerResponse>(
      `/api/scanner?limit=${limit}&max_symbols=${maxSymbols}&workers=${workers}`,
      undefined,
      ANALYSIS_TIMEOUT_MS * 2
    ),
  getUniverse: () =>
    request<UniverseResponse>("/api/universe/nifty50", undefined, ANALYSIS_TIMEOUT_MS),
  getValidation: (ticker: string, timeframe: TimeframeKey = "1D", equity = 100_000, riskPct = 1) =>
    request<ValidationResponse>(
      `/api/validation/${encodeURIComponent(ticker)}?timeframe=${encodeURIComponent(timeframe)}&equity=${equity}&risk_pct=${riskPct}`,
      undefined,
      ANALYSIS_TIMEOUT_MS * 2
    ),
  getDesk: (ticker: string, timeframe: TimeframeKey = "5M", equity = 100_000, riskPct = 1) =>
    request<DeskResponse>(
      `/api/desk/${encodeURIComponent(ticker)}?timeframe=${encodeURIComponent(timeframe)}&equity=${equity}&risk_pct=${riskPct}`,
      undefined,
      ANALYSIS_TIMEOUT_MS * 2
    ),
  getForecast: (ticker: string) =>
    request<ForecastResponse>(
      `/api/forecast/${encodeURIComponent(ticker)}`,
      undefined,
      ANALYSIS_TIMEOUT_MS
    ),
  getNews: () => request<NewsResponse>("/api/news"),
  chat: (ticker: string, timeframe: TimeframeKey, question: string) =>
    request<AssistantResponse>(
      "/api/assistant/chat",
      {
        method: "POST",
        body: JSON.stringify({ ticker, timeframe, question }),
      },
      ANALYSIS_TIMEOUT_MS * 2
    ),
  getAgentAlerts: (ticker?: string, limit = 50) =>
    request<{ items: AgentAlert[] }>(
      `/api/agent/alerts?limit=${limit}${ticker ? `&ticker=${encodeURIComponent(ticker)}` : ""}`
    ),
  recordAlertOutcome: (alertId: number, outcome: string, price?: number | null) =>
    request<AgentAlert>(`/api/agent/alerts/${alertId}/outcome`, {
      method: "POST",
      body: JSON.stringify({ outcome, price: price ?? null }),
    }),

  // -- paper trading -------------------------------------------------------
  getPaperAccount: () => request<PaperAccountResponse>("/api/paper/account"),
  resetPaperAccount: (body: PaperAccountCreate) =>
    request<PaperAccountResponse>("/api/paper/account", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  placePaperOrder: (body: PaperOrderRequest) =>
    request<PaperOrderResponse>("/api/paper/orders", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getPaperTrades: (status?: "open" | "closed", limit = 100) =>
    request<PaperTradesResponse>(
      `/api/paper/trades?limit=${limit}${status ? `&status=${status}` : ""}`
    ),
  closePaperTrade: (tradeId: number, price?: number, reason = "manual") =>
    request<PaperOrderResponse>(`/api/paper/trades/${tradeId}/close`, {
      method: "POST",
      body: JSON.stringify({ price: price ?? null, reason }),
    }),
  markPaperTrade: (tradeId: number, price: number) =>
    request<PaperMarkResponse>(`/api/paper/trades/${tradeId}/mark`, {
      method: "POST",
      body: JSON.stringify({ price }),
    }),
  getPaperJournal: (limit = 50) =>
    request<PaperJournalResponse>(`/api/paper/journal?limit=${limit}`),

  // -- backtest and risk ---------------------------------------------------
  getBacktest: (ticker: string) =>
    request<BacktestResponse>(
      `/api/backtest/${encodeURIComponent(ticker)}`,
      undefined,
      ANALYSIS_TIMEOUT_MS * 2
    ),
  getRiskConfig: () => request<RiskConfigResponse>("/api/risk/config"),
};
