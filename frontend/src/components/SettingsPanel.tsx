import type { HealthResponse, ModelMetricsResponse, PredictionResponse } from "../api/client";
import { formatGeneratedTimestamp, getMarketTimezone } from "../utils/timezone";
import { Icon } from "./icons";

type Props = {
  health: HealthResponse | null;
  prediction: PredictionResponse | null;
  metrics: ModelMetricsResponse | null;
  loading: boolean;
  onRefresh: () => void;
};

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="settings-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

export function SettingsPanel({ health, prediction, metrics, loading, onRefresh }: Props) {
  const average = metrics?.available ? metrics.metrics?.average : undefined;
  const tz = getMarketTimezone(prediction?.ticker);

  return (
    <div className="settings-grid">
      <section className="panel">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="globe" size={15} />
            API &amp; Runtime
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onRefresh}
            disabled={loading}
          >
            <Icon name="refresh" size={14} className={loading ? "spin" : ""} />
            Refresh
          </button>
        </div>
        <div className="panel-body">
          <dl className="settings-list">
            <Row label="API status" value={health?.status ?? "unknown"} />
            <Row label="Environment" value={health?.env ?? "—"} />
            <Row
              label="Health timestamp (UTC)"
              value={health?.time_utc ? new Date(health.time_utc).toUTCString() : "—"}
            />
            <Row
              label="Database"
              value={health ? (health.database_configured ? "Configured" : "Local fallback") : "—"}
            />
            <Row label="S3 bucket" value={health?.s3_bucket ?? "—"} />
            <Row
              label="S3 model"
              value={health ? (health.s3_model_enabled ? "Enabled" : "Local fallback") : "—"}
            />
            <Row
              label="API base URL"
              value="VITE_API_BASE_URL (default http://localhost:8000)"
            />
            <Row
              label="API timeout"
              value="25 seconds per request (client-side abort)"
            />
          </dl>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="sparkles" size={15} />
            Prediction Defaults
          </div>
        </div>
        <div className="panel-body">
          <dl className="settings-list">
            <Row label="Active symbol" value={prediction?.ticker ?? "—"} />
            <Row label="Model used" value={prediction?.model_name ?? "—"} />
            <Row label="Model source" value={prediction?.model_source ?? "—"} />
            <Row label="Data source" value={prediction?.data_source ?? "—"} />
            <Row
              label="Horizon"
              value={prediction ? `${prediction.horizon_minutes} minutes` : "—"}
            />
            <Row
              label="Prediction time"
              value={
                prediction ? formatGeneratedTimestamp(prediction.generated_at, tz) : "—"
              }
            />
            <Row label="Market timezone" value={`${tz.label} · ${tz.iana}`} />
            <Row label="Validated" value={prediction ? (prediction.validated ? "Yes" : "No") : "—"} />
          </dl>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="analysis" size={15} />
            Model Evaluation
          </div>
          <span className={`chip ${metrics?.available ? "up" : "subtle"}`}>
            {metrics?.available ? "Available" : "Not generated"}
          </span>
        </div>
        <div className="panel-body">
          {metrics?.available && average ? (
            <dl className="settings-list">
              <Row label="Artifact" value={metrics.source_path} />
              <Row label="Model" value={metrics.metrics?.model_name ?? "—"} />
              <Row
                label="Walk-forward splits"
                value={String(metrics.metrics?.walk_forward_splits ?? "—")}
              />
              <Row label="MAE" value={average.mae?.toFixed(2) ?? "—"} />
              <Row label="RMSE" value={average.rmse?.toFixed(2) ?? "—"} />
              <Row label="MAPE" value={average.mape == null ? "—" : `${average.mape.toFixed(2)}%`} />
              <Row
                label="Directional accuracy"
                value={
                  average.directional_accuracy == null
                    ? "—"
                    : `${average.directional_accuracy.toFixed(1)}%`
                }
              />
              <Row
                label="Baseline MAE"
                value={average.baseline_mae?.toFixed(2) ?? "—"}
              />
            </dl>
          ) : (
            <p className="muted small">
              {metrics?.message ??
                "No evaluation artifact found. Run the ML training/evaluation pipeline to populate model metrics."}
            </p>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <div className="panel-title">
            <Icon name="shield" size={15} />
            Safety &amp; Scope
          </div>
        </div>
        <div className="panel-body">
          <dl className="settings-list">
            <Row label="Product scope" value="Prediction-only research dashboard" />
            <Row label="Order execution" value="Disabled — no brokerage connected" />
            <Row label="Portfolio tracking" value="Not connected in this build" />
            <Row label="News feed" value="Not connected in this build" />
            <Row label="Authentication" value="Local session (no auth layer in app)" />
            <Row label="Disclaimer" value="Educational use only. Not financial advice." />
          </dl>
        </div>
      </section>
    </div>
  );
}
