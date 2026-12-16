import { useEffect, useState } from "react";
import {
  ApiError,
  api,
  type DataQualityStatus,
  type TimeframeKey,
  type ValidationResponse,
} from "../api/client";

const TIMEFRAMES: TimeframeKey[] = ["1D", "1H", "15M", "5M", "1MIN"];

const ENGINE_LABELS: Record<string, string> = {
  turtle_trend: "Turtle trend",
  mean_reversion: "Mean reversion",
  momentum_breakout: "Momentum breakout",
};

const BACKTEST_METRICS: Array<[string, string]> = [
  ["trades", "Trades"],
  ["win_rate", "Win rate"],
  ["expectancy_r", "Expectancy (R)"],
  ["profit_factor", "Profit factor"],
  ["average_win", "Average win"],
  ["average_loss", "Average loss"],
  ["max_drawdown_pct", "Max drawdown %"],
  ["sharpe_daily_annualized", "Sharpe (daily ann.)"],
  ["sortino_daily_annualized", "Sortino (daily ann.)"],
  ["cagr_pct", "CAGR %"],
  ["total_return_pct", "Total return %"],
];

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "n/a";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "n/a";
    return Math.abs(value) >= 1000 ? value.toLocaleString() : value.toString();
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

function formatTimestamp(value?: string | null): string {
  if (!value) return "n/a";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function Metric({ label, value, hint }: { label: string; value: unknown; hint?: string }) {
  return (
    <div className="metric-tile" title={hint}>
      <span className="metric-label">{label}</span>
      <span className="metric-value num">{formatValue(value)}</span>
      {hint && <span className="metric-hint">{hint}</span>}
    </div>
  );
}

function QualityBadge({ status }: { status: DataQualityStatus }) {
  return <span className={`quality-badge quality-${status.toLowerCase()}`}>{status}</span>;
}

type TurtleSystem = {
  status?: string;
  long_breakout_level?: number | null;
  short_breakout_level?: number | null;
  long_breakout?: boolean;
  short_breakout?: boolean;
};

export function ValidationView({ ticker }: { ticker: string }) {
  const [timeframe, setTimeframe] = useState<TimeframeKey>("1D");
  const [data, setData] = useState<ValidationResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getValidation(ticker, timeframe)
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((err) => {
        if (cancelled) return;
        setData(null);
        setError(
          err instanceof ApiError
            ? `${err.detail} (HTTP ${err.status})`
            : err instanceof Error
              ? err.message
              : "Validation request failed."
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [ticker, timeframe]);

  const decision = data?.decision;
  const regime = data?.regime;
  const quality = data?.data_quality;
  const turtle = data?.multi_timeframe.timeframes[data.timeframe]?.engines?.turtle as
    | { system_1?: TurtleSystem; system_2?: TurtleSystem }
    | undefined;

  return (
    <div className="validation-view">
      <div className="validation-toolbar">
        <div className="segmented">
          {TIMEFRAMES.map((key) => (
            <button
              key={key}
              type="button"
              className={key === timeframe ? "segmented-btn active" : "segmented-btn"}
              onClick={() => setTimeframe(key)}
            >
              {key === "1MIN" ? "1m" : key}
            </button>
          ))}
        </div>
        {quality && <QualityBadge status={quality.status} />}
        {loading && <span className="chip subtle">Loading…</span>}
      </div>

      {error && (
        <div className="error-strip" role="alert">
          <span>{error}</span>
        </div>
      )}

      {data && decision && regime && quality && (
        <>
          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Market regime</h2>
              <span className="panel-meta">
                {data.timeframe} · {formatTimestamp(regime.data_timestamp)}
              </span>
            </header>
            <div className="metric-grid">
              <Metric label="ADX(14)" value={regime.adx} />
              <Metric label="+DI" value={regime.plus_di} />
              <Metric label="−DI" value={regime.minus_di} />
              <Metric label="EMA200" value={regime.ema200} />
              <Metric label="EMA200 slope %" value={regime.ema200_slope_pct} />
              <Metric label="Trend" value={regime.trend_direction ?? regime.ema200_direction} />
              <Metric label="Regime" value={regime.regime_label ?? regime.regime} />
              <Metric label="Close" value={quality.last_completed_candle?.close} />
            </div>
            <p className="validation-note">{regime.regime_reason}</p>
            <div className="validation-flags">
              <span className="chip subtle">{regime.macro_regime.status}</span>
              <span className="chip subtle">{regime.reflexivity.status}</span>
            </div>
            <p className="validation-note">{regime.macro_regime.reason}</p>
            <p className="validation-note">{regime.reflexivity.reason}</p>
          </section>

          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Strategy engines</h2>
              <span className="panel-meta">2 of 3 required · missing evidence never votes</span>
            </header>
            <div className="engine-grid">
              {Object.entries(decision.engines).map(([name, state]) => (
                <div key={name} className={`engine-card engine-${state.status}`}>
                  <div className="engine-head">
                    <strong>{ENGINE_LABELS[name] ?? name}</strong>
                    <span className="engine-status">{state.status.toUpperCase()}</span>
                  </div>
                  <p>{state.reason}</p>
                </div>
              ))}
            </div>
            <div className="turtle-grid">
              {[
                ["Turtle System 1", turtle?.system_1, "20-bar"],
                ["Turtle System 2", turtle?.system_2, "55-bar"],
              ].map(([label, system, window]) => {
                const item = system as TurtleSystem | undefined;
                return (
                  <div key={String(label)} className="turtle-card">
                    <div className="engine-head">
                      <strong>{String(label)}</strong>
                      <span className="chip subtle">{String(window)}</span>
                    </div>
                    <div className="metric-grid compact">
                      <Metric label="Long level" value={item?.long_breakout_level} />
                      <Metric label="Short level" value={item?.short_breakout_level} />
                      <Metric label="Long break" value={item?.long_breakout} />
                      <Metric label="Short break" value={item?.short_breakout} />
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="validation-note">
              System 1 and System 2 levels are reported separately; they are never merged.
            </p>
          </section>

          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Signal validation</h2>
              <span className="panel-meta">{decision.confidence_status}</span>
            </header>
            <div className={`decision-banner decision-${decision.decision.toLowerCase().replace(/[^a-z]+/g, "-")}`}>
              <strong>{decision.decision}</strong>
              <span>{decision.direction ? decision.direction.toUpperCase() : "No direction"}</span>
            </div>
            <div className="vote-grid">
              <div>
                <span className="metric-label">Long votes</span>
                <strong className="num">{decision.long_vote_count}</strong>
                <p>{decision.long_votes.join(", ") || "none"}</p>
              </div>
              <div>
                <span className="metric-label">Short votes</span>
                <strong className="num">{decision.short_vote_count}</strong>
                <p>{decision.short_votes.join(", ") || "none"}</p>
              </div>
              <div>
                <span className="metric-label">Unverifiable</span>
                <strong className="num">{decision.unverifiable_engines.length}</strong>
                <p>{decision.unverifiable_engines.join(", ") || "none"}</p>
              </div>
            </div>
            <ul className="reason-list">
              {decision.reasons.length ? (
                decision.reasons.map((reason, index) => <li key={index}>{reason}</li>)
              ) : (
                <li>No rejection reason was recorded.</li>
              )}
            </ul>
            <p className="validation-note">{decision.note}</p>
          </section>

          <div className="validation-two-col">
            <section className="panel validation-panel">
              <header className="panel-head">
                <h2>Risk & trade plan</h2>
                <span className="panel-meta">Paper only</span>
              </header>
              <div className="metric-grid">
                <Metric label="Entry risk / unit" value={decision.stop_plan?.risk_per_unit} />
                <Metric label="Stop" value={decision.stop_plan?.effective_stop} />
                <Metric label="Target" value={decision.reward_to_risk?.target} />
                <Metric label="Reward : risk" value={decision.reward_to_risk?.display} />
                <Metric label="Quantity" value={decision.position_sizing?.quantity} />
                <Metric label="Max loss" value={decision.position_sizing?.estimated_max_loss} />
                <Metric label="Open risk" value={decision.risk?.open_risk} />
                <Metric label="Remaining 2% capacity" value={decision.risk?.remaining_capacity} />
              </div>
              <p className="validation-note">
                Time stop: {decision.stop_plan?.time_stop?.rule ?? "not evaluated"} ·
                Pyramiding allowed: {formatValue(decision.stop_plan?.pyramiding?.allowed)} ·
                Averaging down: {formatValue(decision.stop_plan?.pyramiding?.averaging_down)}
              </p>
              {decision.position_sizing?.reasons?.length ? (
                <ul className="reason-list">
                  {decision.position_sizing.reasons.map((reason, index) => (
                    <li key={index}>{reason}</li>
                  ))}
                </ul>
              ) : null}
            </section>

            <section className="panel validation-panel">
              <header className="panel-head">
                <h2>Data quality</h2>
                <QualityBadge status={quality.status} />
              </header>
              <div className="metric-grid">
                <Metric label="Provider" value={quality.provider} />
                <Metric label="Exchange" value={quality.exchange} />
                <Metric label="Instrument" value={quality.instrument} />
                <Metric label="Rows" value={quality.rows} />
                <Metric label="Age (min)" value={quality.age_minutes} />
                <Metric label="Market open" value={quality.market_open} />
                <Metric label="Provider timestamp" value={formatTimestamp(quality.provider_timestamp)} />
                <Metric label="Backend receipt" value={formatTimestamp(quality.backend_receipt_timestamp)} />
              </div>
              <p className="validation-note">
                Last completed candle: {formatTimestamp(quality.last_completed_candle?.timestamp)} ·{" "}
                {formatValue(quality.last_completed_candle?.close)}
              </p>
              {quality.forming_candle && (
                <p className="validation-note">
                  Forming candle excluded from signals: {formatTimestamp(quality.forming_candle.timestamp)}
                </p>
              )}
              {quality.issues.length > 0 && (
                <ul className="reason-list">
                  {quality.issues.map((issue, index) => (
                    <li key={index}>{issue}</li>
                  ))}
                </ul>
              )}
              <p className="validation-note">{quality.data_freshness_note}</p>
            </section>
          </div>

          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Multi-timeframe matrix</h2>
              <span className="panel-meta">Independent views · no combined score</span>
            </header>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>TF</th>
                    <th>Direction</th>
                    <th>Regime</th>
                    <th>ADX</th>
                    <th>+DI</th>
                    <th>−DI</th>
                    <th>EMA200</th>
                    <th>Data timestamp</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.values(data.multi_timeframe.timeframes).map((row) => (
                    <tr key={row.timeframe}>
                      <td>{row.label}</td>
                      <td>{row.status === "ok" ? row.independent_direction : row.reason}</td>
                      <td>{row.regime ?? "n/a"}</td>
                      <td className="num">{formatValue(row.adx)}</td>
                      <td className="num">{formatValue(row.plus_di)}</td>
                      <td className="num">{formatValue(row.minus_di)}</td>
                      <td className="num">{formatValue(row.ema200)}</td>
                      <td>{formatTimestamp(row.data_timestamp)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="validation-note">{data.multi_timeframe.note}</p>
          </section>

          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Historical backtest</h2>
              <span className="panel-meta">
                {data.backtest.available
                  ? `${data.backtest.period?.bars ?? "?"} bars · in-sample`
                  : data.backtest.reason}
              </span>
            </header>
            {data.backtest.available && data.backtest.metrics ? (
              <>
                <div className="metric-grid">
                  {BACKTEST_METRICS.map(([key, label]) => (
                    <Metric key={key} label={label} value={data.backtest.metrics?.[key]} />
                  ))}
                </div>
                <div className="validation-two-col">
                  <div>
                    <h3 className="subhead">By engine</h3>
                    <ul className="reason-list">
                      {Object.entries(data.backtest.by_engine ?? {}).map(([name, item]) => (
                        <li key={name}>
                          {name}: {item.trades} trades · win {formatValue(item.win_rate)} · expectancy{" "}
                          {formatValue(item.expectancy_r)}R · PnL {formatValue(item.total_pnl)}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <h3 className="subhead">By regime</h3>
                    <ul className="reason-list">
                      {Object.entries(data.backtest.by_regime ?? {}).map(([name, item]) => (
                        <li key={name}>
                          {name}: {item.trades} trades · win {formatValue(item.win_rate)} · expectancy{" "}
                          {formatValue(item.expectancy_r)}R · PnL {formatValue(item.total_pnl)}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </>
            ) : (
              <p className="validation-note">{data.backtest.reason}</p>
            )}
            <p className="validation-note">
              Historical sample statistics only. They do not predict future accuracy.
            </p>
          </section>

          <section className="panel validation-panel">
            <header className="panel-head">
              <h2>Portfolio risk parity</h2>
              <span className="panel-meta">{data.risk_parity.available ? "Available" : "Unavailable"}</span>
            </header>
            {data.risk_parity.available ? null : (
              <ul className="reason-list">
                {data.risk_parity.reasons.map((reason, index) => (
                  <li key={index}>{reason}</li>
                ))}
              </ul>
            )}
            <p className="validation-note">Real-money execution: {formatValue(data.limits.real_money_execution)} · Max concurrent risk {data.limits.max_concurrent_risk_pct}% · Minimum R:R {data.limits.minimum_reward_to_risk}:1</p>
            <p className="validation-note">{data.disclaimer}</p>
          </section>
        </>
      )}
    </div>
  );
}
