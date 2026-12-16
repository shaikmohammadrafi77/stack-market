import type { IconName } from "./components/icons";

export type View =
  | "dashboard"
  | "desk"
  | "overview"
  | "watchlist"
  | "analysis"
  | "predictions"
  | "mtf"
  | "candles"
  | "dependency"
  | "scanner"
  | "signals"
  | "validation"
  | "backtest"
  | "risk"
  | "paper"
  | "history"
  | "settings";

export type NavGroup = "workspace" | "research" | "account";

export type NavItem = {
  id: View;
  label: string;
  icon: IconName;
  group: NavGroup;
};

export const NAV_ITEMS: NavItem[] = [
  { id: "dashboard", label: "Dashboard", icon: "grid", group: "workspace" },
  { id: "desk", label: "AI Trading Desk", icon: "sparkles", group: "workspace" },
  { id: "overview", label: "Market Overview", icon: "overview", group: "workspace" },
  { id: "watchlist", label: "Watchlist", icon: "watchlist", group: "workspace" },
  { id: "mtf", label: "Multi-Timeframe", icon: "layers", group: "workspace" },
  { id: "candles", label: "Candle Intelligence", icon: "candles", group: "workspace" },
  { id: "dependency", label: "Market Dependency", icon: "globe", group: "workspace" },
  { id: "scanner", label: "Stock Scanner", icon: "search", group: "workspace" },
  { id: "signals", label: "Trading Signals", icon: "signal", group: "research" },
  { id: "validation", label: "System Validation", icon: "flask", group: "research" },
  { id: "analysis", label: "Stock Analysis", icon: "analysis", group: "research" },
  { id: "predictions", label: "AI Predictions", icon: "sparkles", group: "research" },
  { id: "backtest", label: "Backtesting", icon: "flask", group: "research" },
  { id: "risk", label: "Risk Management", icon: "shield", group: "research" },
  { id: "paper", label: "Paper Trading", icon: "wallet", group: "account" },
  { id: "history", label: "Trade History", icon: "receipt", group: "account" },
  { id: "settings", label: "Settings", icon: "settings", group: "account" },
];

export const NAV_GROUPS: Array<{ id: NavGroup; label: string }> = [
  { id: "workspace", label: "Workspace" },
  { id: "research", label: "Research & trading" },
  { id: "account", label: "Account" },
];

export const PAGE_META: Record<
  View,
  { eyebrow: string; title: string; description: string; dataView: boolean }
> = {
  dashboard: {
    eyebrow: "Workspace",
    title: "Market Dashboard",
    description: "Live index levels, intraday charts and the 1-hour AI forecast in one view.",
    dataView: true,
  },
  desk: {
    eyebrow: "AI trading assistant",
    title: "AI Trading Desk",
    description:
      "Live price and AI entry shown separately, 15-minute forecast, multi-timeframe confluence, news ticker, alerts and a grounded chart assistant.",
    dataView: true,
  },
  overview: {
    eyebrow: "Markets",
    title: "Market Overview",
    description: "Breadth, index performance and watchlist volume at a glance.",
    dataView: true,
  },
  watchlist: {
    eyebrow: "Markets",
    title: "Watchlist",
    description: "Track your symbols with live last price, change and intraday trend.",
    dataView: true,
  },
  mtf: {
    eyebrow: "Multi-timeframe",
    title: "Timeframe Matrix",
    description:
      "1Y, monthly, weekly and daily structure through to 1m execution — each timeframe with a single job.",
    dataView: true,
  },
  candles: {
    eyebrow: "Candlestick intelligence",
    title: "Candle & Pattern Engine",
    description:
      "19 reversal, continuation and indecision patterns with observable facts, pressure inference and confirmation status.",
    dataView: true,
  },
  dependency: {
    eyebrow: "Market dependency",
    title: "NIFTY, Sector & Relative Strength",
    description:
      "Rolling correlation, relative strength, breadth and price-volume divergence versus NIFTY 50.",
    dataView: true,
  },
  scanner: {
    eyebrow: "Universe scan",
    title: "NIFTY 50 Scanner",
    description:
      "Live constituents, multi-timeframe confluence and honest no-trade flags. Bounded scan, partial results labelled.",
    dataView: true,
  },
  signals: {
    eyebrow: "Decision engine",
    title: "Trading Signals",
    description:
      "BUY, SELL, WAIT or NO TRADE from nine timeframes with explicit evidence, gates and invalidation.",
    dataView: true,
  },
  validation: {
    eyebrow: "Engine validation",
    title: "Trading System Validation",
    description:
      "Turtle System 1/2, mean reversion, momentum, regime, data quality, risk sizing and no-look-ahead backtest — every value sourced or marked unavailable.",
    dataView: true,
  },
  analysis: {
    eyebrow: "Research",
    title: "Stock Analysis",
    description: "Interactive candlesticks, volume and the model's 1-hour target.",
    dataView: true,
  },
  predictions: {
    eyebrow: "AI Research",
    title: "AI Predictions",
    description: "Forecast details, confidence, risk and recent model activity.",
    dataView: true,
  },
  backtest: {
    eyebrow: "Research",
    title: "Backtesting",
    description:
      "Chronological hold-out and walk-forward evaluation with costs, slippage and a buy-and-hold benchmark.",
    dataView: true,
  },
  risk: {
    eyebrow: "Guardrails",
    title: "Risk Management",
    description:
      "Position sizing, daily loss, drawdown, open-position, session and cooldown limits for paper trading.",
    dataView: true,
  },
  paper: {
    eyebrow: "Simulation",
    title: "Paper Trading",
    description:
      "Simulated execution only. Every order passes mandatory stop-loss, risk/reward and portfolio gates.",
    dataView: true,
  },
  history: {
    eyebrow: "Journal",
    title: "Trade History",
    description: "Closed and open paper trades, performance statistics and the audit journal.",
    dataView: true,
  },
  settings: {
    eyebrow: "Account",
    title: "Settings",
    description: "Runtime configuration reported by the prediction API.",
    dataView: false,
  },
};
