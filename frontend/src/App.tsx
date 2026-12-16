import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  api,
  type AnalysisResponse,
  type HealthResponse,
  type ModelMetricsResponse,
  type PredictionHistoryItem,
  type PredictionResponse,
  type TradingSetup,
} from "./api/client";
import { TickerSelector, WATCHLIST_TICKERS } from "./components/TickerSelector";
import { PriceChart } from "./components/PriceChart";
import { PredictionCard } from "./components/PredictionCard";
import { MetricsPanel } from "./components/MetricsPanel";
import { MarketOverview } from "./components/MarketOverview";
import { MoversPanel } from "./components/MoversPanel";
import { ActivityPanel } from "./components/ActivityPanel";
import { ComparisonPanel } from "./components/ComparisonPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { Sidebar } from "./components/Sidebar";
import { TopNav } from "./components/TopNav";
import { Icon } from "./components/icons";
import { SymbolBar } from "./components/SymbolBar";
import { TimeframeMatrix } from "./components/TimeframeMatrix";
import { CandleIntelligence } from "./components/CandleIntelligence";
import { DependencyView } from "./components/DependencyView";
import { ScannerView } from "./components/ScannerView";
import { DecisionCard } from "./components/DecisionCard";
import { ValidationView } from "./components/ValidationView";
import { DeskView } from "./components/DeskView";
import { PaperTradingView, type PaperDraft } from "./components/PaperTradingView";
import { TradeHistoryView } from "./components/TradeHistoryView";
import { BacktestView } from "./components/BacktestView";
import { RiskView } from "./components/RiskView";
import { PAGE_META, type View } from "./navigation";
import { quoteFromPrediction, type QuoteInfo } from "./utils/quotes";

const DEFAULT_TICKER = "^NSEI";
const INDEX_TICKERS = ["^NSEI", "^BSESN"];
const QUOTE_WORKERS = 3;
const ANALYSIS_VIEWS: View[] = ["mtf", "candles", "dependency", "signals", "validation"];

export function App() {
  const [view, setView] = useState<View>("dashboard");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [ticker, setTicker] = useState(DEFAULT_TICKER);
  const [sector, setSector] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [prediction, setPrediction] = useState<PredictionResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<ModelMetricsResponse | null>(null);
  const [quotes, setQuotes] = useState<Record<string, QuoteInfo>>({});
  const [history, setHistory] = useState<PredictionHistoryItem[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [paperDraft, setPaperDraft] = useState<PaperDraft | null>(null);
  const [bookRefreshKey, setBookRefreshKey] = useState(0);
  const primeInFlight = useRef<Set<string>>(new Set());
  const booted = useRef(false);
  const analysisKey = useRef("");

  const loadHistory = async () => {
    try {
      const result = await api.getHistory(undefined, 8);
      setHistory(result.items);
      setHistoryError(null);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to load prediction history";
      setHistoryError(message);
    }
  };

  const load = async (nextTicker?: string) => {
    const target = (nextTicker ?? ticker).trim().toUpperCase();
    if (!target) {
      setErrorStatus(null);
      setError("Please enter a ticker symbol (e.g. AAPL, INFY.NS, ^NSEI).");
      return;
    }

    setLoading(true);
    setError(null);
    setErrorStatus(null);

    try {
      const [predictionResult, healthResult, metricsResult] = await Promise.allSettled([
        api.getPrediction(target),
        api.getHealth(),
        api.getModelMetrics(),
      ]);

      if (healthResult.status === "fulfilled") setHealth(healthResult.value);
      if (metricsResult.status === "fulfilled") setMetrics(metricsResult.value);

      if (predictionResult.status === "fulfilled") {
        setPrediction(predictionResult.value);
        setTicker(target);
        setQuotes((previous) => ({
          ...previous,
          [target]: quoteFromPrediction(predictionResult.value),
        }));
      } else {
        const reason = predictionResult.reason;
        if (reason instanceof ApiError) {
          setErrorStatus(reason.status);
          setError(reason.status === 503 ? reason.detail : `${reason.detail} (HTTP ${reason.status})`);
        } else {
          setError(reason?.message || "Failed to load prediction");
        }
        setPrediction(null);
        setTicker(target);
      }

      void loadHistory();
    } finally {
      setLoading(false);
    }
  };

  const loadAnalysis = useCallback(async (target: string, nextSector: string) => {
    setAnalysisLoading(true);
    setAnalysisError(null);
    try {
      const result = await api.getAnalysis(target, nextSector || null);
      setAnalysis(result);
    } catch (err) {
      if (err instanceof ApiError) {
        setAnalysisError(
          err.status === 401
            ? "Provider authentication required. Set a valid access token to load live analysis."
            : err.status === 503
              ? err.detail
              : err.detail
        );
      } else {
        setAnalysisError(err instanceof Error ? err.message : "Analysis failed.");
      }
      setAnalysis(null);
    } finally {
      setAnalysisLoading(false);
    }
  }, []);

  const primeQuotes = async (tickers: string[]) => {
    const queue = Array.from(
      new Set(
        tickers
          .map((candidate) => candidate.trim().toUpperCase())
          .filter((candidate) => candidate.length > 0)
      )
    );

    const worker = async () => {
      while (queue.length > 0) {
        const key = queue.shift();
        if (!key || primeInFlight.current.has(key)) continue;
        primeInFlight.current.add(key);
        try {
          const result = await api.getPrediction(key);
          setQuotes((previous) => ({ ...previous, [key]: quoteFromPrediction(result) }));
        } catch {
          // Leave the placeholder until the user selects the symbol.
        } finally {
          primeInFlight.current.delete(key);
        }
      }
    };

    await Promise.allSettled(Array.from({ length: QUOTE_WORKERS }, () => worker()));
    void loadHistory();
  };

  useEffect(() => {
    if (booted.current) return;
    booted.current = true;

    void load(DEFAULT_TICKER);
    const background = [...INDEX_TICKERS, ...WATCHLIST_TICKERS].filter(
      (candidate) => candidate !== DEFAULT_TICKER
    );
    void primeQuotes(background);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [view]);

  useEffect(() => {
    if (!ANALYSIS_VIEWS.includes(view)) return;
    const key = `${ticker}|${sector}`;
    if (analysisKey.current === key) return;
    analysisKey.current = key;
    void loadAnalysis(ticker, sector);
  }, [view, ticker, sector, loadAnalysis]);

  useEffect(() => {
    if (view === "paper" || view === "history" || view === "risk") {
      setBookRefreshKey((value) => value + 1);
    }
  }, [view]);

  const selectTicker = (nextTicker: string) => {
    const normalized = nextTicker.trim().toUpperCase();
    if (!normalized) return;
    setTicker(normalized);
    if (view === "settings") {
      setView("dashboard");
      void load(normalized);
      return;
    }
    if (
      ANALYSIS_VIEWS.includes(view) ||
      view === "scanner" ||
      view === "backtest" ||
      view === "desk"
    ) {
      analysisKey.current = "";
      return;
    }
    void load(normalized);
  };

  const refreshAnalysis = () => {
    analysisKey.current = "";
    void loadAnalysis(ticker, sector);
  };

  const prefillPaper = (setup: TradingSetup, confluence: number) => {
    setPaperDraft({ ticker, setup, confluence });
    setView("paper");
  };

  const navigate = (nextView: View) => setView(nextView);
  const meta = PAGE_META[view];
  const refresh = () => void load(ticker);
  const showSymbolBar =
    ANALYSIS_VIEWS.includes(view) || view === "scanner" || view === "desk";
  const activeError = ANALYSIS_VIEWS.includes(view) ? analysisError : error;

  return (
    <div className="app-shell">
      <Sidebar
        view={view}
        onNavigate={navigate}
        health={health}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />
      {sidebarOpen && (
        <button
          type="button"
          className="sidebar-scrim"
          aria-label="Close navigation overlay"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <div className="app-main">
        <TopNav
          ticker={ticker}
          loading={loading}
          quotes={quotes}
          health={health}
          prediction={prediction}
          onSelect={selectTicker}
          onMenu={() => setSidebarOpen(true)}
        />
        <div className={`load-strip${loading ? " active" : ""}`} aria-hidden="true" />

        <main className="content">
          <div className="page-head">
            <div>
              <span className="page-eyebrow">{meta.eyebrow}</span>
              <h1>{meta.title}</h1>
              <p>{meta.description}</p>
            </div>
            <div className="page-actions">
              <span className="chip subtle">
                <Icon name="shield" size={13} />
                {view === "paper" || view === "history" || view === "risk"
                  ? "Paper only"
                  : "No real-money execution"}
              </span>
              {meta.dataView && (
                <button type="button" className="btn btn-ghost" onClick={refresh} disabled={loading}>
                  <Icon name="refresh" size={15} className={loading ? "spin" : ""} />
                  Refresh
                </button>
              )}
            </div>
          </div>

          {showSymbolBar && (
            <SymbolBar
              value={ticker}
              loading={analysisLoading}
              onSubmit={selectTicker}
              onRefresh={refreshAnalysis}
              hint={
                view === "scanner"
                  ? "Selecting a scan row sets the active symbol."
                  : view === "backtest"
                    ? "The backtest uses its own symbol field."
                    : undefined
              }
            />
          )}

          {activeError && (
            <div className={`error-strip ${errorStatus === 503 ? "devonly" : ""}`} role="alert">
              <Icon name="alert" size={16} />
              <span>
                {errorStatus === 503 ? (
                  <>
                    <strong>Prediction unavailable (HTTP 503):</strong> {activeError}
                  </>
                ) : (
                  <>
                    <strong>Could not load data:</strong> {activeError}
                  </>
                )}
              </span>
            </div>
          )}

          {view === "dashboard" && (
            <>
              <MarketOverview quotes={quotes} onSelect={selectTicker} />
              <div className="dashboard-grid">
                <div className="grid-main">
                  <PriceChart
                    prediction={prediction}
                    ticker={ticker}
                    error={error}
                    loading={loading}
                  />
                  <div className="split-grid">
                    <TickerSelector
                      value={ticker}
                      loading={loading}
                      quotes={quotes}
                      onSelect={selectTicker}
                    />
                    <MoversPanel quotes={quotes} onSelect={selectTicker} />
                  </div>
                  <ComparisonPanel ticker={ticker} quotes={quotes} onSelect={selectTicker} />
                </div>

                <aside className="grid-side">
                  <PredictionCard
                    prediction={prediction}
                    loading={loading}
                    metrics={metrics}
                    onRefresh={refresh}
                  />
                  <ActivityPanel
                    items={history}
                    loading={loading}
                    error={historyError}
                    onSelect={selectTicker}
                  />
                  <MetricsPanel prediction={prediction} health={health} metrics={metrics} />
                </aside>
              </div>
            </>
          )}

          {view === "desk" && <DeskView ticker={ticker} />}

          {view === "overview" && (
            <>
              <MarketOverview quotes={quotes} onSelect={selectTicker} />
              <div className="overview-grid">
                <TickerSelector
                  value={ticker}
                  loading={loading}
                  quotes={quotes}
                  onSelect={selectTicker}
                />
                <div className="stack">
                  <ComparisonPanel ticker={ticker} quotes={quotes} onSelect={selectTicker} />
                  <MoversPanel quotes={quotes} onSelect={selectTicker} />
                </div>
              </div>
              <PriceChart prediction={prediction} ticker={ticker} error={error} loading={loading} />
            </>
          )}

          {view === "watchlist" && (
            <>
              <div className="watchlist-grid">
                <TickerSelector
                  value={ticker}
                  loading={loading}
                  quotes={quotes}
                  onSelect={selectTicker}
                />
                <div className="stack">
                  <MoversPanel quotes={quotes} onSelect={selectTicker} />
                  <ComparisonPanel ticker={ticker} quotes={quotes} onSelect={selectTicker} />
                </div>
              </div>
              <PriceChart prediction={prediction} ticker={ticker} error={error} loading={loading} />
            </>
          )}

          {view === "mtf" && (
            <div className="mtf-layout">
              <TimeframeMatrix analysis={analysis} loading={analysisLoading} />
              <DecisionCard analysis={analysis} loading={analysisLoading} onRefresh={refreshAnalysis} />
            </div>
          )}

          {view === "signals" && (
            <div className="signals-layout">
              <DecisionCard
                analysis={analysis}
                loading={analysisLoading}
                onRefresh={refreshAnalysis}
                onPrefill={prefillPaper}
              />
              <TimeframeMatrix analysis={analysis} loading={analysisLoading} />
            </div>
          )}

          {view === "candles" && (
            <CandleIntelligence ticker={ticker} analysis={analysis} />
          )}

          {view === "validation" && <ValidationView ticker={ticker} />}

          {view === "dependency" && (
            <DependencyView
              analysis={analysis}
              loading={analysisLoading}
              sector={sector}
              onSectorChange={setSector}
            />
          )}

          {view === "scanner" && (
            <ScannerView activeTicker={ticker} onSelectTicker={selectTicker} />
          )}

          {view === "paper" && (
            <PaperTradingView
              draft={paperDraft}
              onDraftConsumed={() => setPaperDraft(null)}
              currentPrice={analysis?.price ?? null}
              onChanged={() => setBookRefreshKey((value) => value + 1)}
            />
          )}

          {view === "history" && (
            <TradeHistoryView
              refreshKey={bookRefreshKey}
              onOpenTrades={() => setView("paper")}
            />
          )}

          {view === "backtest" && (
            <BacktestView ticker={ticker} onSelectTicker={selectTicker} />
          )}

          {view === "risk" && <RiskView refreshKey={bookRefreshKey} />}

          {view === "analysis" && (
            <>
              <PriceChart prediction={prediction} ticker={ticker} error={error} loading={loading} />
              <div className="analysis-grid">
                <PredictionCard
                  prediction={prediction}
                  loading={loading}
                  metrics={metrics}
                  onRefresh={refresh}
                />
                <div className="stack">
                  <MetricsPanel prediction={prediction} health={health} metrics={metrics} />
                  <ComparisonPanel ticker={ticker} quotes={quotes} onSelect={selectTicker} />
                </div>
              </div>
            </>
          )}

          {view === "predictions" && (
            <>
              <div className="analysis-grid">
                <PredictionCard
                  prediction={prediction}
                  loading={loading}
                  metrics={metrics}
                  onRefresh={refresh}
                />
                <div className="stack">
                  <MetricsPanel prediction={prediction} health={health} metrics={metrics} />
                  <ActivityPanel
                    items={history}
                    loading={loading}
                    error={historyError}
                    onSelect={selectTicker}
                  />
                </div>
              </div>
              <ComparisonPanel ticker={ticker} quotes={quotes} onSelect={selectTicker} />
            </>
          )}

          {view === "settings" && (
            <SettingsPanel
              health={health}
              prediction={prediction}
              metrics={metrics}
              loading={loading}
              onRefresh={refresh}
            />
          )}
        </main>

        <footer className="disclaimer-bar">
          <span>Educational research only. Not financial advice. No accuracy is promised.</span>
          <span className="disclaimer-meta">
            <Icon name="shield" size={13} />
            Paper trading only · Real-money execution disabled
          </span>
        </footer>
      </div>
    </div>
  );
}
