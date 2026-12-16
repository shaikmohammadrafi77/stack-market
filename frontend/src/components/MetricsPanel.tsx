import { HealthResponse, ModelMetricsResponse, PredictionResponse } from "../api/client";

type Props = {
  prediction: PredictionResponse | null;
  health: HealthResponse | null;
  metrics?: ModelMetricsResponse | null;
};

export function MetricsPanel({ prediction, health, metrics }: Props) {
  const avg = metrics?.metrics?.average;

  return (
    <div className="card">
      <h3 style={{ marginTop: 0, marginBottom: 10, fontSize: 16 }}>System / Model Status</h3>

      <div className="metric">
        <div className="k">Environment</div>
        <div className="v small">{health?.env ?? "-"}</div>
      </div>

      <div className="metric">
        <div className="k">S3 Bucket (configured)</div>
        <div className="v small">{health?.s3_bucket ?? "stockmarket01"}</div>
      </div>

      <div className="metric">
        <div className="k">S3 Model Enabled</div>
        <div className="v small">{health ? (health.s3_model_enabled ? "Yes" : "No (using local/naive fallback)") : "-"}</div>
      </div>

      <div className="metric">
        <div className="k">Database Configured</div>
        <div className="v small">{health ? (health.database_configured ? "Yes" : "No (using local fallback)") : "-"}</div>
      </div>

      <div className="metric">
        <div className="k">Model Used (last response)</div>
        <div className="v small">{prediction?.model_name ?? "-"}</div>
      </div>

      {metrics?.available && avg ? (
        <div className="metric">
          <div className="k">
            Offline Evaluation ({metrics.metrics?.model_name ?? "model"}, {metrics.metrics?.walk_forward_splits ?? "-"} splits)
          </div>
          <div className="v small">
            MAE {avg.mae?.toFixed(2) ?? "-"} | RMSE {avg.rmse?.toFixed(2) ?? "-"} | MAPE {avg.mape?.toFixed(2) ?? "-"}% | Dir Acc {avg.directional_accuracy?.toFixed(1) ?? "-"}%
          </div>
        </div>
      ) : (
        <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>
          Production metrics (MAE/RMSE/MAPE/directional accuracy, drift) will appear here once the evaluation pipeline is wired to persisted results.
        </p>
      )}
    </div>
  );
}
