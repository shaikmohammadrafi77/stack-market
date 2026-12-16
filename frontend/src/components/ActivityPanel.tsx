import type { PredictionHistoryItem } from "../api/client";
import { formatPct, timeAgo } from "../utils/format";
import { isIndianTicker } from "../utils/timezone";
import { formatPrice } from "../utils/currency";
import { getTickerMeta } from "../utils/tickers";
import { Icon } from "./icons";

type Props = {
  items: PredictionHistoryItem[];
  loading: boolean;
  error?: string | null;
  onSelect: (ticker: string) => void;
  className?: string;
};

export function ActivityPanel({ items, loading, error, onSelect, className = "" }: Props) {
  return (
    <section className={`panel activity-panel ${className}`} aria-label="Recent prediction activity">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="clock" size={15} />
          Recent Predictions
        </div>
        <span className="chip subtle">{items.length}</span>
      </div>

      <div className="panel-body">
        {loading && items.length === 0 ? (
          <>
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
          </>
        ) : items.length === 0 ? (
          <div className="activity-empty">
            <span className="empty-icon sm">
              <Icon name="database" size={16} />
            </span>
            <p>
              {error
                ? `Prediction history is unavailable: ${error}`
                : "No stored predictions yet. Generate a forecast to start the activity log."}
            </p>
          </div>
        ) : (
          <div className="activity-list">
            {items.map((item) => {
              const direction = item.predicted_change_pct >= 0 ? "up" : "down";
              const meta = getTickerMeta(item.ticker);
              const currency = isIndianTicker(item.ticker) ? "INR" : "USD";

              return (
                <button
                  key={item.id}
                  type="button"
                  className="activity-row"
                  onClick={() => onSelect(item.ticker)}
                  title={`Load ${item.ticker}`}
                >
                  <span className={`activity-icon ${direction}`}>
                    <Icon
                      name={direction === "up" ? "arrowUpRight" : "arrowDownRight"}
                      size={15}
                    />
                  </span>
                  <span className="activity-main">
                    <strong>
                      {meta.symbol}
                      <small>{item.horizon_minutes}m</small>
                    </strong>
                    <span>
                      Target {formatPrice(item.predicted_close, currency)} ·{" "}
                      <span className={direction}>{formatPct(item.predicted_change_pct)}</span>
                    </span>
                  </span>
                  <span className="activity-time">{timeAgo(item.created_at)}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
