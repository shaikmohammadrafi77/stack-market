import type { HealthResponse, ModelMetricsResponse, PredictionResponse } from "../api/client";
import { formatPct } from "../utils/format";
import { Icon } from "./icons";

type Props = {
  prediction: PredictionResponse | null;
  health: HealthResponse | null;
  metrics?: ModelMetricsResponse | null;
  className?: string;
};

function StatRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function EvalStat({
  label,
  value,
  suffix = "",
}: {
  label: string;
  value: number | undefined;
  suffix?: string;
}) {
  return (
    <div className="eval-stat">
      <span>{label}</span>
      <strong>{value == null || !Number.isFinite(value) ? "—" : `${value.toFixed(2)}${suffix}`}</strong>
    </div>
  );
}

export function MetricsPanel({ prediction, health, metrics, className = "" }: Props) {
  const average = metrics?.available ? metrics.metrics?.average : undefined;
  const beatsBaseline =
    average &&
    (average.beats_baseline_mae || average.beats_baseline_rmse || average.beats_baseline_mape);

  return (
    <section className={`panel metrics-panel ${className}`} aria-label="Model and system status">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="cpu" size={15} />
          Model &amp; System
        </div>
        <span className={`status-pill ${health?.status === "ok" ? "ok" : "warn"}`}>
          <span className="status-dot" aria-hidden="true" />
          {health?.status ?? "unknown"}
        </span>
      </div>

      <div className="panel-body">
        <dl className="stat-list">
          <StatRow label="Environment" value={health?.env ?? "—"} />
          <StatRow label="Model used" value={prediction?.model_name ?? "—"} />
          <StatRow label="Prediction source" value={prediction?.model_source ?? "—"} />
          <StatRow label="Data source" value={prediction?.data_source ?? "—"} />
          <StatRow label="Horizon" value={prediction ? `${prediction.horizon_minutes} min` : "—"} />
          <StatRow
            label="Database"
            value={health ? (health.database_configured ? "Configured" : "Local fallback") : "—"}
          />
          <StatRow
            label="S3 model"
            value={health ? (health.s3_model_enabled ? "Enabled" : "Local fallback") : "—"}
          />
          <StatRow label="S3 bucket" value={health?.s3_bucket ?? "—"} />
        </dl>

        <div className="eval-block">
          <div className="eval-head">
            <span className="eval-title">
              <Icon name="analysis" size={13} />
              Offline evaluation
            </span>
            {beatsBaseline && <span className="chip up">Beats baseline</span>}
          </div>

          {metrics?.available && average ? (
            <>
              <div className="eval-meta">
                <span>{metrics.metrics?.model_name ?? "model"}</span>
                <span>{metrics.metrics?.walk_forward_splits ?? "—"} walk-forward splits</span>
              </div>
              <div className="eval-grid">
                <EvalStat label="MAE" value={average.mae} />
                <EvalStat label="RMSE" value={average.rmse} />
                <EvalStat label="MAPE" value={average.mape} suffix="%" />
                <EvalStat
                  label="Dir. accuracy"
                  value={average.directional_accuracy}
                  suffix="%"
                />
              </div>
              <div className="eval-foot">
                <span>
                  Baseline MAE{" "}
                  <strong>{average.baseline_mae == null ? "—" : average.baseline_mae.toFixed(2)}</strong>
                </span>
                <span>
                  MAPE{" "}
                  <strong>
                    {average.baseline_mape == null ? "—" : formatPct(average.baseline_mape, 2)}
                  </strong>
                </span>
              </div>
            </>
          ) : (
            <p className="muted small">
              {metrics?.message ??
                "Evaluation metrics (MAE / RMSE / MAPE / directional accuracy) appear once the training pipeline writes results."}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
