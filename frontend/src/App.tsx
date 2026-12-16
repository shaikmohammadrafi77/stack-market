import { useEffect, useState } from "react";
import { ApiError, api, HealthResponse, ModelMetricsResponse, PredictionResponse } from "./api/client";
import { TickerSelector } from "./components/TickerSelector";
import { PriceChart } from "./components/PriceChart";
import { PredictionCard } from "./components/PredictionCard";
import { MetricsPanel } from "./components/MetricsPanel";

export function App() {
  const [ticker, setTicker] = useState("AAPL");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [prediction, setPrediction] = useState<PredictionResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<ModelMetricsResponse | null>(null);

  const load = async (nextTicker?: string) => {
    const t = (nextTicker ?? ticker).trim().toUpperCase();
    if (!t) {
      setErrorStatus(null);
      setError("Please enter a ticker symbol (e.g. AAPL, INFY.NS, ^NSEI).");
      return;
    }
    setLoading(true);
    setError(null);
    setErrorStatus(null);
    try {
      const [predResult, healthResult, metricsResult] = await Promise.allSettled([
        api.getPrediction(t),
        api.getHealth(),
        api.getModelMetrics(),
      ]);

      if (healthResult.status === "fulfilled") setHealth(healthResult.value);
      if (metricsResult.status === "fulfilled") setMetrics(metricsResult.value);

      if (predResult.status === "fulfilled") {
        setPrediction(predResult.value);
        setTicker(t);
      } else {
        const err = predResult.reason;
        if (err instanceof ApiError) {
          setErrorStatus(err.status);
          // 503 message must come from API detail text
          setError(err.status === 503 ? err.detail : `${err.detail} (HTTP ${err.status})`);
        } else {
          setError(err?.message || "Failed to load prediction");
        }
        setPrediction(null);
        setTicker(t);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load("AAPL");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="page">
      <header className="header">
        <div>
          <h1>Stock Predictor</h1>
          <p className="sub">1-hour-ahead close prediction (5-min candles) — educational demo</p>
        </div>
        <div className={`badge ${health?.status === "ok" ? "ok" : "warn"}`}>
          API: {health?.status ?? "unknown"}
        </div>
      </header>

      <div className="disclaimer">
        <strong>Educational use only.</strong> Not financial advice. Predictions can be wrong, especially during volatility/news events.
      </div>

      {prediction && (
        <div className={`notice ${prediction.validated ? "ok" : "warn"}`}>
          <div><strong>Model validation:</strong> {prediction.validated ? "validated" : "NOT validated on unseen data (validated=false)"}.</div>
          <div><strong>Development-only notice:</strong> {prediction.data_source_note || "No additional source note returned by API."}</div>
        </div>
      )}

      <TickerSelector
        value={ticker}
        loading={loading}
        onChange={setTicker}
        onSubmit={(nextTicker?: string) => void load(typeof nextTicker === "string" ? nextTicker : ticker)}
      />

      {error && (
        <div className={`error ${errorStatus === 503 ? "devonly" : ""}`}>
          {errorStatus === 503 ? (
            <>
              <strong>Prediction unavailable (HTTP 503):</strong> {error}
            </>
          ) : (
            <>Error: {error}</>
          )}
        </div>
      )}

      <div className="grid">
        <PredictionCard prediction={prediction} loading={loading} />
        <MetricsPanel prediction={prediction} health={health} metrics={metrics} />
      </div>

      <PriceChart prediction={prediction} ticker={ticker} error={error} />

      <footer className="footer">
        <span>Backend: /api/health, /api/health/db, /api/health/s3, /api/predict, /api/model-metrics</span>
        <span>Bucket: {health?.s3_bucket ?? "stockmarket01"}</span>
      </footer>
    </div>
  );
}
