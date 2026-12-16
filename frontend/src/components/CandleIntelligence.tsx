import { useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type AnalysisResponse,
  type CandlePattern,
  type CandlesResponse,
  type TimeframeKey,
} from "../api/client";
import {
  formatDateIst,
  formatNumber,
  regimeLabel,
  statusTone,
} from "../utils/trading";
import { CandleChart } from "./CandleChart";
import { Icon } from "./icons";

type Props = {
  ticker: string;
  analysis: AnalysisResponse | null;
  onSelectTicker?: (ticker: string) => void;
};

const TIMEFRAMES: Array<{ key: TimeframeKey; label: string; hint: string }> = [
  { key: "1Y", label: "1Y", hint: "Secular context" },
  { key: "1MO", label: "1Mo", hint: "Primary cycle" },
  { key: "1W", label: "1W", hint: "Intermediate trend" },
  { key: "1D", label: "1D", hint: "Swing structure" },
  { key: "1H", label: "1H", hint: "Pattern evidence" },
  { key: "30M", label: "30m", hint: "Dependency" },
  { key: "15M", label: "15m", hint: "Dependency" },
  { key: "5M", label: "5m", hint: "Setup trigger" },
  { key: "1MIN", label: "1m", hint: "Execution only" },
];

export function CandleIntelligence({ ticker, analysis }: Props) {
  const [timeframe, setTimeframe] = useState<TimeframeKey>("1H");
  const [data, setData] = useState<CandlesResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "confirmed" | "provisional">("all");
  const [showOverlay, setShowOverlay] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getCandles(ticker, timeframe, 260)
      .then((result) => {
        if (active) setData(result);
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (err instanceof ApiError) {
          setError(err.status === 401 ? "Provider authentication required to load candles." : err.detail);
        } else {
          setError(err instanceof Error ? err.message : "Candles unavailable.");
        }
        setData(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [ticker, timeframe]);

  const patterns = useMemo(() => {
    if (!data) return [];
    const list = [...data.patterns].sort((a, b) => b.index - a.index);
    if (filter === "all") return list;
    return list.filter((pattern) =>
      filter === "confirmed"
        ? pattern.confirmation_status === "confirmed"
        : pattern.confirmation_status === "provisional"
    );
  }, [data, filter]);

  const markers = useMemo(() => {
    if (!data) return [];
    return data.patterns
      .filter((pattern) => filter === "all" || pattern.confirmation_status !== "unconfirmed")
      .map((pattern) => ({
        index: pattern.index,
        label: pattern.name,
        direction: pattern.direction,
        status: pattern.confirmation_status,
      }));
  }, [data, filter]);

  const overview = analysis?.timeframes[timeframe];
  const overlay = showOverlay && analysis?.decision.levels
    ? {
        entry: analysis.decision.levels.entry,
        stop: analysis.decision.levels.stop_loss,
        target1: analysis.decision.levels.target_1,
        target2: analysis.decision.levels.target_2,
      }
    : undefined;

  const stats = useMemo(() => {
    const groups = new Map<string, { name: string; direction: string; sample: number; hits: number; returnSum: number; returnCount: number }>();
    for (const pattern of data?.patterns ?? []) {
      const key = `${pattern.name}|${pattern.direction}`;
      const entry =
        groups.get(key) ??
        { name: pattern.name, direction: pattern.direction, sample: 0, hits: 0, returnSum: 0, returnCount: 0 };
      entry.sample += 1;
      groups.set(key, entry);
    }
    return Array.from(groups.values()).sort((a, b) => b.sample - a.sample);
  }, [data]);

  return (
    <div className="candle-view">
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="candles" size={16} />
            {ticker} · {data?.label ?? timeframe}
          </span>
          <div className="panel-actions">
            <span className={`chip ${data?.market.market_open ? "up" : "subtle"}`}>
              {data?.market.market_open ? "Market open" : "Market closed"}
            </span>
            <span className="chip subtle">{overview?.status ?? "loading"}</span>
          </div>
        </div>

        <div className="timeframe-tabs">
          {TIMEFRAMES.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`tf-tab${timeframe === item.key ? " active" : ""}`}
              onClick={() => setTimeframe(item.key)}
            >
              <strong>{item.label}</strong>
              <small>{item.hint}</small>
            </button>
          ))}
        </div>

        <div className="panel-body">
          {error ? (
            <div className="error-strip" role="alert">
              <Icon name="alert" size={16} />
              <span>{error}</span>
            </div>
          ) : loading && !data ? (
            <div className="skeleton skeleton-hero" />
          ) : (
            <>
              <div className="chart-subbar">
                <span className="chart-source">
                  {data?.responsibility} · {data?.rows ?? 0} candles ·{" "}
                  {data?.patterns.length ?? 0} pattern hits
                </span>
                <div className="panel-actions">
                  <button
                    type="button"
                    className={`chip ${showOverlay ? "up" : "subtle"}`}
                    onClick={() => setShowOverlay((value) => !value)}
                  >
                    <Icon name="signal" size={12} /> Signal levels
                  </button>
                  <span className="chip subtle">
                    <span className="legend-swatch up" /> bullish
                  </span>
                  <span className="chip subtle">
                    <span className="legend-swatch down" /> bearish
                  </span>
                </div>
              </div>

              <CandleChart
                candles={data?.candles ?? []}
                levels={data ? [...data.levels.supports, ...data.levels.resistances] : []}
                markers={markers}
                overlay={overlay}
                height={380}
              />

              {data && (
                <div className="chart-legend">
                  <span className="legend-item">
                    <span className="legend-swatch volume" /> Volume (20% pane)
                  </span>
                  <span className="legend-item">
                    <span className="legend-swatch prediction" /> Dashed lines: support / resistance
                  </span>
                  <span className="legend-item">
                    Triangles: pattern hits (solid = confirmed)
                  </span>
                  <span className="chart-source">
                    {data.candles.length > 0
                      ? `${formatDateIst(data.candles[0]?.timestamp, false)} → ${formatDateIst(
                          data.candles[data.candles.length - 1]?.timestamp
                        )} IST`
                      : "no bars"}
                  </span>
                </div>
              )}
            </>
          )}
        </div>
      </section>

      <div className="candle-grid">
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="search" size={16} />
              Detected patterns
            </span>
            <div className="tabs mini">
              {(["all", "confirmed", "provisional"] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  className={`tab${filter === value ? " active" : ""}`}
                  onClick={() => setFilter(value)}
                >
                  {value}
                </button>
              ))}
            </div>
          </div>
          <div className="panel-body">
            {patterns.length === 0 ? (
              <p className="muted small">
                No patterns match this filter. Absence of a pattern is not a signal.
              </p>
            ) : (
              <div className="pattern-list">
                {patterns.slice(0, 14).map((pattern) => (
                  <PatternRow key={`${pattern.name}-${pattern.index}`} pattern={pattern} />
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="flask" size={16} />
              In-sample pattern frequency
            </span>
            <span className="chip warn">descriptive only</span>
          </div>
          <div className="panel-body">
            {stats.length === 0 ? (
              <p className="muted small">No pattern statistics for this window.</p>
            ) : (
              <>
                <div className="pattern-stat-table" role="table">
                  <div className="pattern-stat-head" role="row">
                    <span>Pattern</span>
                    <span>Bias</span>
                    <span>Count</span>
                  </div>
                  {stats.map((stat) => (
                    <div key={`${stat.name}-${stat.direction}`} className="pattern-stat-row" role="row">
                      <span>{stat.name}</span>
                      <span
                        className={`chip ${
                          stat.direction === "bullish"
                            ? "up"
                            : stat.direction === "bearish"
                              ? "down"
                              : "warn"
                        }`}
                      >
                        {stat.direction}
                      </span>
                      <span className="num">{stat.sample}</span>
                    </div>
                  ))}
                </div>
                <p className="muted small">
                  Counts are detections inside the displayed window, not a hit rate. Forward
                  statistics are only shown by the decision engine when a full in-sample study is
                  computed — never as a probability of future profit.
                </p>
              </>
            )}
          </div>
        </section>
      </div>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="layers" size={16} />
            Timeframe context
          </span>
          <span className={`chip ${statusTone(overview?.status)}`}>{overview?.status ?? "—"}</span>
        </div>
        <div className="panel-body">
          <div className="indicator-grid compact">
            <div className="indicator-cell">
              <span>Regime</span>
              <strong>{regimeLabel(overview?.regime)}</strong>
            </div>
            <div className="indicator-cell">
              <span>Score</span>
              <strong className="num">{overview?.score ?? "—"}</strong>
            </div>
            <div className="indicator-cell">
              <span>Candles</span>
              <strong className="num">{overview?.rows ?? "—"}</strong>
            </div>
            <div className="indicator-cell">
              <span>Responsibility</span>
              <strong className="small">{overview?.responsibility ?? "—"}</strong>
            </div>
          </div>
          {data?.latest_candle && (
            <div className="pattern-row" style={{ marginTop: 12 }}>
              <div className="pattern-main">
                <strong>Latest candle breakdown</strong>
                <span className={`chip ${data.latest_candle.provisional ? "warn" : "subtle"}`}>
                  {data.latest_candle.provisional ? "provisional bar" : "completed bar"}
                </span>
                <span className="chip subtle">{data.latest_candle.pressure_inference.bias.replace(/_/g, " ")}</span>
              </div>
              <p className="pattern-desc">
                <strong>Observed facts:</strong> {data.latest_candle.observable_facts.summary}
              </p>
              <p className="pattern-desc muted">
                <strong>Pressure inference:</strong> {data.latest_candle.pressure_inference.statement}{" "}
                <small>({data.latest_candle.pressure_inference.confidence_note})</small>
              </p>
            </div>
          )}
          {data && data.patterns.length === 0 && (
            <p className="muted small">
              No candlestick pattern met the geometry and context rules on this timeframe. The engine
              stays neutral instead of forcing a pattern.
            </p>
          )}
        </div>
      </section>
    </div>
  );
}

function PatternRow({ pattern }: { pattern: CandlePattern }) {
  const tone =
    pattern.direction === "bullish"
      ? "up"
      : pattern.direction === "bearish"
        ? "down"
        : "warn";
  return (
    <div className="pattern-row">
      <div className="pattern-main">
        <span className={`chip ${tone}`}>{pattern.direction}</span>
        <strong>{pattern.name}</strong>
        <span className="chip subtle">{pattern.pattern_type}</span>
        <span className={`chip ${statusTone(pattern.confirmation_status)}`}>
          {pattern.confirmation_status}
        </span>
      </div>
      <div className="pattern-meta">
        <span>{formatDateIst(pattern.timestamp)}</span>
        <span>body/range {formatNumber(pattern.body_to_range, 2)}</span>
        <span>
          shadows ↑{formatNumber(pattern.upper_shadow_pct, 2)} ↓{formatNumber(pattern.lower_shadow_pct, 2)}
        </span>
        <span>prior trend {pattern.prior_trend}</span>
        <span className={pattern.context_ok ? "up" : "muted"}>
          S/R context {pattern.context_ok ? "ok" : "weak"}
        </span>
        <span className={pattern.volume_confirmed ? "up" : "muted"}>
          volume {pattern.volume_ratio == null ? "—" : `${formatNumber(pattern.volume_ratio, 2)}×`}
        </span>
        <span>confirm @ {formatNumber(pattern.confirmation_price, 2)}</span>
      </div>
      <p className="pattern-desc">
        <strong>Observed:</strong> {pattern.observable_facts?.summary ?? pattern.description}
      </p>
      {pattern.pressure_inference && (
        <p className="pattern-desc muted">
          <strong>Inference:</strong> {pattern.pressure_inference.statement}
        </p>
      )}
    </div>
  );
}
