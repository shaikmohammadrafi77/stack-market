import { PredictionResponse } from "../api/client";
import { formatPrice, formatSignedPrice } from "../utils/currency";
import { formatGeneratedTimestamp, getMarketTimezone } from "../utils/timezone";

type Props = {
  prediction: PredictionResponse | null;
  loading: boolean;
  onSubmitWithTicker?: (ticker: string) => void;
};

export function PredictionCard({ prediction, loading }: Props) {
  if (loading && !prediction) {
    return <div className="card"><p className="muted">Loading prediction...</p></div>;
  }
  if (!prediction) {
    return <div className="card"><p className="muted">No prediction loaded yet.</p></div>;
  }

  const delta = prediction.predicted_close - prediction.last_close;
  const up = delta >= 0;
  const tz = getMarketTimezone(prediction.ticker);

  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>Prediction ({prediction.horizon_minutes} min horizon)</div>
          <h2 style={{ margin: "4px 0 0" }}>{prediction.ticker}</h2>
        </div>
        <span className="pill">{prediction.model_name}</span>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", marginTop: 10 }}>
        <div className="metric">
          <div className="k">Last Close</div>
          <div className="v">{formatPrice(prediction.last_close, prediction.currency)}</div>
        </div>
        <div className="metric">
          <div className="k">Predicted Close (1h)</div>
          <div className="v" style={{ color: up ? "#047857" : "#b91c1c" }}>
            {formatPrice(prediction.predicted_close, prediction.currency)}
          </div>
        </div>
        <div className="metric">
          <div className="k">Expected Change</div>
          <div className="v small" style={{ color: up ? "#047857" : "#b91c1c" }}>
            {formatSignedPrice(delta, prediction.currency)} ({up ? "+" : ""}{prediction.predicted_change_pct.toFixed(2)}%)
          </div>
        </div>
        <div className="metric">
          <div className="k">Validated on unseen data</div>
          <div className={`v small ${prediction.validated ? "ok-text" : "warn-text"}`}>
            {prediction.validated ? "true" : "false"}
          </div>
        </div>
      </div>

      <div className="source-grid">
        <div className="metric"><div className="k">Model source</div><div className="v small">{prediction.model_source}</div></div>
        <div className="metric"><div className="k">Data source</div><div className="v small">{prediction.data_source}</div></div>
        <div className="metric full"><div className="k">Data source note</div><div className="v small">{prediction.data_source_note || "-"}</div></div>
        <div className="metric full"><div className="k">API disclaimer</div><div className="v small">{prediction.disclaimer}</div></div>
      </div>

      <p className="muted" style={{ marginBottom: 0, fontSize: 12 }}>
        Generated: {formatGeneratedTimestamp(prediction.generated_at, tz)}
      </p>
    </div>
  );
}
