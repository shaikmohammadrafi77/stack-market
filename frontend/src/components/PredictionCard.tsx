import type { ModelMetricsResponse, PredictionResponse } from "../api/client";
import {
  directionFromPct,
  directionLabel,
  realizedHorizonMovePct,
  riskFromMovePct,
} from "../utils/analytics";
import { formatPct } from "../utils/format";
import { formatPrice, formatSignedPrice } from "../utils/currency";
import { formatGeneratedTimestamp, getMarketTimezone } from "../utils/timezone";
import { Icon } from "./icons";

type Props = {
  prediction: PredictionResponse | null;
  loading: boolean;
  metrics?: ModelMetricsResponse | null;
  onRefresh?: () => void;
};

export function PredictionCard({ prediction, loading, metrics, onRefresh }: Props) {
  if (loading && !prediction) {
    return (
      <section className="panel prediction-panel" aria-label="AI prediction">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="sparkles" size={15} />
            AI Prediction
          </div>
        </div>
        <div className="panel-body">
          <div className="skeleton skeleton-hero" />
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
          <p className="muted small pulse">Generating forecast…</p>
        </div>
      </section>
    );
  }

  if (!prediction) {
    return (
      <section className="panel prediction-panel" aria-label="AI prediction">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="sparkles" size={15} />
            AI Prediction
          </div>
        </div>
        <div className="empty-chart compact">
          <span className="empty-icon">
            <Icon name="sparkles" size={22} />
          </span>
          <strong>No forecast loaded</strong>
          <p>Choose a symbol to generate a 1-hour close prediction.</p>
        </div>
      </section>
    );
  }

  const direction = directionFromPct(prediction.predicted_change_pct);
  const label = directionLabel(direction);
  const delta = prediction.predicted_close - prediction.last_close;
  const tz = getMarketTimezone(prediction.ticker);
  const volatility = realizedHorizonMovePct(prediction, prediction.horizon_minutes);
  const risk = riskFromMovePct(volatility);
  const average = metrics?.available ? metrics.metrics?.average : undefined;
  const confidence =
    average?.directional_accuracy != null && Number.isFinite(average.directional_accuracy)
      ? Math.min(Math.max(average.directional_accuracy, 0), 100)
      : null;

  const directionIcon =
    direction === "up" ? "trendingUp" : direction === "down" ? "trendingDown" : "overview";

  return (
    <section className="panel prediction-panel" aria-label="AI prediction">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="sparkles" size={15} />
          AI Prediction
          <span className="chip subtle">{prediction.horizon_minutes}m</span>
        </div>
        <div className="panel-actions">
          {!prediction.validated && <span className="chip warn">Unvalidated</span>}
          {onRefresh && (
            <button
              type="button"
              className="icon-btn sm"
              onClick={onRefresh}
              disabled={loading}
              aria-label="Refresh prediction"
              title="Refresh prediction"
            >
              <Icon name="refresh" size={15} className={loading ? "spin" : ""} />
            </button>
          )}
        </div>
      </div>

      <div className="panel-body">
        <div className={`ai-hero ${direction}`}>
          <div className="ai-hero-top">
            <span className={`ai-direction ${direction}`}>
              <Icon name={directionIcon} size={15} />
              {label}
            </span>
            <span className="ai-symbol">{prediction.ticker}</span>
          </div>

          <span className="ai-label">Predicted close</span>
          <span className="ai-price">
            {formatPrice(prediction.predicted_close, prediction.currency)}
          </span>
          <span className={`ai-delta ${direction}`}>
            {formatSignedPrice(delta, prediction.currency)} · {formatPct(prediction.predicted_change_pct)}
          </span>

          <div className="ai-meter">
            <div className="meter-head">
              <span>Model confidence</span>
              <strong>{confidence == null ? "—" : `${confidence.toFixed(1)}%`}</strong>
            </div>
            <div className="meter-track">
              <span
                className="meter-fill"
                style={{ width: `${confidence == null ? 0 : confidence}%` }}
              />
            </div>
            <p>
              {confidence == null
                ? "No evaluation artifact found — directional confidence is unavailable."
                : "Walk-forward directional accuracy from the latest evaluation artifact."}
            </p>
          </div>
        </div>

        <div className="ai-risk-row">
          <span className={`risk-pill ${risk?.tone ?? "flat"}`}>
            <Icon name="shield" size={14} />
            {risk ? `${risk.level} risk` : "Risk unavailable"}
          </span>
          <span className="ai-risk-note">
            {volatility == null
              ? "Not enough bars for a volatility estimate."
              : `≈${volatility.toFixed(2)}% expected ${prediction.horizon_minutes}m move`}
          </span>
        </div>

        <p className="ai-summary">
          {label} case: the model projects{" "}
          <strong>{formatPrice(prediction.predicted_close, prediction.currency)}</strong> for{" "}
          {prediction.ticker} over the next {prediction.horizon_minutes} minutes,{" "}
          {prediction.predicted_change_pct >= 0 ? "up" : "down"}{" "}
          {Math.abs(prediction.predicted_change_pct).toFixed(2)}% from the last close of{" "}
          {formatPrice(prediction.last_close, prediction.currency)}. Source:{" "}
          {prediction.data_source}.
        </p>

        <dl className="detail-grid">
          <div className="detail-wide">
            <dt>Prediction time</dt>
            <dd>{formatGeneratedTimestamp(prediction.generated_at, tz)}</dd>
          </div>
          <div>
            <dt>Timezone</dt>
            <dd>
              {tz.label} · {tz.iana}
            </dd>
          </div>
          <div>
            <dt>Last close</dt>
            <dd>{formatPrice(prediction.last_close, prediction.currency)}</dd>
          </div>
          <div className="detail-wide">
            <dt>Data source</dt>
            <dd className="mono">{prediction.data_source}</dd>
          </div>
          <div>
            <dt>Model</dt>
            <dd className="mono">{prediction.model_name}</dd>
          </div>
          <div>
            <dt>Validated</dt>
            <dd className={prediction.validated ? "up" : "warn-text"}>
              {prediction.validated ? "Yes" : "No"}
            </dd>
          </div>
        </dl>

        {prediction.data_source_note && (
          <div className="source-note">
            <span>Source note</span>
            <p>{prediction.data_source_note}</p>
          </div>
        )}

        <p className="disclaimer-inline">
          <Icon name="alert" size={12} />
          {prediction.disclaimer}
        </p>
      </div>
    </section>
  );
}
