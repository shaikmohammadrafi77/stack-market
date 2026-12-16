import { useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  type BacktestResponse,
  type BacktestRun,
} from "../api/client";
import { formatPct } from "../utils/format";
import { formatDateIst, formatInteger, formatNumber } from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  ticker: string;
  onSelectTicker: (ticker: string) => void;
};

export function BacktestView({ ticker, onSelectTicker }: Props) {
  const [symbol, setSymbol] = useState(ticker);
  const [data, setData] = useState<BacktestResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  const run = async (target = symbol) => {
    const normalized = target.trim().toUpperCase();
    if (!normalized) return;
    setLoading(true);
    setError(null);
    try {
      const result = await api.getBacktest(normalized);
      setData(result);
      setSymbol(normalized);
      onSelectTicker(normalized);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.status === 401 ? "Provider authentication required for backtest data." : err.detail);
      } else {
        setError(err instanceof Error ? err.message : "Backtest failed.");
      }
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void run(ticker);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const full = data?.full_sample;
  const metrics = full?.metrics;

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="flask" size={16} />
            Daily trend baseline
          </span>
          <div className="panel-actions">
            <span className="chip warn">simulation only</span>
          </div>
        </div>
        <div className="panel-body">
          <div className="backtest-controls">
            <label className="inline-select grow">
              <span>Symbol</span>
              <input
                value={symbol}
                onChange={(event) => setSymbol(event.target.value)}
                placeholder="RELIANCE.NS"
              />
            </label>
            <button type="button" className="btn btn-primary" onClick={() => void run()} disabled={loading}>
              <Icon name="refresh" size={15} className={loading ? "spin" : ""} />
              {loading ? "Running…" : "Run backtest"}
            </button>
            <span className="chip subtle">
              long-only · 1 position · ATR stop/target · next-bar fills
            </span>
          </div>

          {error && (
            <div className="error-strip" role="alert">
              <Icon name="alert" size={16} />
              <span>{error}</span>
            </div>
          )}

          {data && (
            <p className="muted small">
              {data.ticker} · {formatInteger(data.candles)} daily candles ·{" "}
              {formatDateIst(data.period.start, false)} → {formatDateIst(data.period.end, false)} · source{" "}
              {data.source ?? "unknown"}
            </p>
          )}

          {loading && !data ? (
            <div className="skeleton skeleton-hero" />
          ) : full && !full.available ? (
            <div className="empty-chart compact">
              <strong>Backtest unavailable</strong>
              <p>{full.reason ?? "Not enough history for this symbol."}</p>
            </div>
          ) : metrics ? (
            <>
              <div className="performance-grid">
                <Metric label="Total return" value={formatPct(metrics.total_return_pct, 2)} tone={tone(metrics.total_return_pct)} />
                <Metric label="Buy & hold" value={formatPct(metrics.benchmark_return_pct, 2)} />
                <Metric
                  label="Excess return"
                  value={formatPct(metrics.excess_return_pct, 2)}
                  tone={tone(metrics.excess_return_pct)}
                />
                <Metric label="Trades" value={formatInteger(metrics.trades)} />
                <Metric label="Win rate" value={metrics.win_rate == null ? "—" : `${formatNumber(metrics.win_rate, 1)}%`} />
                <Metric label="Profit factor" value={formatNumber(metrics.profit_factor, 2)} />
                <Metric label="Expectancy" value={formatNumber(metrics.expectancy, 2)} tone={tone(metrics.expectancy)} />
                <Metric label="Max drawdown" value={`${formatNumber(metrics.max_drawdown_pct, 2)}%`} tone="warn" />
                <Metric label="Avg win" value={formatNumber(metrics.avg_win, 2)} tone="up" />
                <Metric label="Avg loss" value={formatNumber(metrics.avg_loss, 2)} tone="down" />
                <Metric label="Sharpe (daily)" value={formatNumber(metrics.sharpe, 2)} />
                <Metric label="Sortino (daily)" value={formatNumber(metrics.sortino, 2)} />
                <Metric label="Exposure" value={`${formatNumber(metrics.exposure_pct, 1)}%`} />
                <Metric label="Avg trade return" value={formatPct(metrics.avg_trade_return_pct, 2)} />
              </div>
              <p className="muted small">
                Costs: {data?.costs_note} Signals are evaluated on a completed bar and filled at the
                next open, so there is no look-ahead. Win rate alone is never treated as success.
              </p>
            </>
          ) : null}
        </div>
      </section>

      {data?.chronological_split && (
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="layers" size={16} />
              Chronological split
            </span>
            <span className="chip subtle">train 60% · validation 20% · hold-out 20%</span>
          </div>
          <div className="panel-body">
            {!data.chronological_split.available ? (
              <p className="muted small">{data.chronological_split.reason}</p>
            ) : (
              <>
                <div className="split-windows">
                  {Object.entries(data.chronological_split.windows ?? {}).map(([name, window]) => (
                    <div key={name} className="split-window">
                      <span className="split-title">{name.replace(/_/g, " ")}</span>
                      {window.period && (
                        <small>
                          {formatDateIst(window.period.start, false)} → {formatDateIst(window.period.end, false)}
                        </small>
                      )}
                      <WindowMetrics window={window} />
                    </div>
                  ))}
                </div>
                <p className="muted small">{data.chronological_split.note}</p>
              </>
            )}
          </div>
        </section>
      )}

      {data?.walk_forward && (
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="cpu" size={16} />
              Walk-forward evaluation
            </span>
            {data.walk_forward.aggregate_out_of_sample && (
              <span className="chip subtle">
                {data.walk_forward.aggregate_out_of_sample.folds_evaluated} folds
              </span>
            )}
          </div>
          <div className="panel-body">
            {!data.walk_forward.available ? (
              <p className="muted small">{data.walk_forward.reason}</p>
            ) : (
              <>
                {data.walk_forward.aggregate_out_of_sample && (
                  <div className="performance-grid compact">
                    <Metric
                      label="Mean test return"
                      value={formatPct(data.walk_forward.aggregate_out_of_sample.mean_test_return_pct, 2)}
                      tone={tone(data.walk_forward.aggregate_out_of_sample.mean_test_return_pct)}
                    />
                    <Metric
                      label="Mean test profit factor"
                      value={formatNumber(data.walk_forward.aggregate_out_of_sample.mean_test_profit_factor, 2)}
                    />
                    <Metric
                      label="Positive folds"
                      value={`${data.walk_forward.aggregate_out_of_sample.positive_folds}/${data.walk_forward.aggregate_out_of_sample.folds_evaluated}`}
                    />
                  </div>
                )}
                <div className="fold-table" role="table" aria-label="Walk-forward folds">
                  <div className="fold-head" role="row">
                    <span>Fold</span>
                    <span>Test window</span>
                    <span>Selected params</span>
                    <span>Test return</span>
                    <span>Test PF</span>
                    <span>Test trades</span>
                    <span>Test max DD</span>
                  </div>
                  {(data.walk_forward.folds ?? []).map((fold) => (
                    <div key={fold.fold} className="fold-row" role="row">
                      <span className="num">{fold.fold}</span>
                      <span className="small">
                        {formatDateIst(fold.test_period.start, false)} →{" "}
                        {formatDateIst(fold.test_period.end, false)}
                      </span>
                      <span className="small mono">
                        {Object.entries(fold.selected_params)
                          .map(([key, value]) => `${key}=${value}`)
                          .join(" · ")}
                      </span>
                      <span className={`num ${tone(fold.test_metrics?.total_return_pct)}`}>
                        {formatPct(fold.test_metrics?.total_return_pct, 2)}
                      </span>
                      <span className="num">{formatNumber(fold.test_metrics?.profit_factor, 2)}</span>
                      <span className="num">{formatInteger(fold.test_metrics?.trades)}</span>
                      <span className="num">{formatNumber(fold.test_metrics?.max_drawdown_pct, 2)}%</span>
                    </div>
                  ))}
                </div>
                <p className="muted small">{data.walk_forward.note}</p>
              </>
            )}
          </div>
        </section>
      )}

      {data && (
        <>
          <section className="panel">
            <div className="panel-head">
              <span className="panel-title">
                <Icon name="alert" size={16} />
                Known limitations
              </span>
              <span className="chip warn">read before use</span>
            </div>
            <div className="panel-body">
              <ul className="rule-list">
                {data.limitations.map((limitation) => (
                  <li key={limitation}>{limitation}</li>
                ))}
                <li>
                  Confidence is not calibrated from this backtest. No percentage win probability is
                  claimed anywhere in the product.
                </li>
              </ul>
            </div>
          </section>

          {full?.trades && full.trades.length > 0 && (
            <section className="panel">
              <div className="panel-head">
                <span className="panel-title">
                  <Icon name="receipt" size={16} />
                  Sample trades
                </span>
                <span className="chip subtle">last {Math.min(8, full.trades.length)}</span>
              </div>
              <div className="panel-body">
                <div className="json-block small">
                  {[...full.trades].slice(-8).reverse().map((trade, index) => (
                    <div key={index} className="sample-trade">
                      <span>{String(trade.entry_time ?? "")}</span>
                      <span className="num">{String(trade.entry_price ?? "—")}</span>
                      <span>→</span>
                      <span className="num">{String(trade.exit_price ?? "—")}</span>
                      <span className="num">{String(trade.exit_reason ?? "—")}</span>
                      <strong className={`num ${Number(trade.pnl) >= 0 ? "up" : "down"}`}>
                        {String(trade.pnl ?? "—")}
                      </strong>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          )}
        </>
      )}
    </>
  );
}

function WindowMetrics({ window }: { window: BacktestRun }) {
  if (!window.available || !window.metrics) {
    return <p className="muted small">{window.reason ?? "Unavailable for this window."}</p>;
  }
  const metrics = window.metrics;
  return (
    <div className="window-metrics">
      <span>
        return <strong className={`num ${tone(metrics.total_return_pct)}`}>{formatPct(metrics.total_return_pct, 2)}</strong>
      </span>
      <span>
        trades <strong className="num">{metrics.trades}</strong>
      </span>
      <span>
        PF <strong className="num">{formatNumber(metrics.profit_factor, 2)}</strong>
      </span>
      <span>
        max DD <strong className="num">{formatNumber(metrics.max_drawdown_pct, 2)}%</strong>
      </span>
      <span>
        win rate{" "}
        <strong className="num">{metrics.win_rate == null ? "—" : `${formatNumber(metrics.win_rate, 1)}%`}</strong>
      </span>
    </div>
  );
}

function Metric({
  label,
  value,
  tone = "flat",
}: {
  label: string;
  value: string;
  tone?: "up" | "down" | "warn" | "flat";
}) {
  return (
    <div className="performance-cell">
      <span>{label}</span>
      <strong className={`num ${tone}`}>{value}</strong>
    </div>
  );
}

function tone(value: number | null | undefined): "up" | "down" | "flat" {
  if (value == null || !Number.isFinite(value)) return "flat";
  return value >= 0 ? "up" : "down";
}
