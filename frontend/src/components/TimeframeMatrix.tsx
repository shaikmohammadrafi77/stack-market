import { useState } from "react";
import type { AnalysisResponse, TimeframeAnalysis, TimeframeKey } from "../api/client";
import { formatDateIst, formatInteger, formatNumber, regimeLabel, regimeTone, scoreTone, statusTone } from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  analysis: AnalysisResponse | null;
  loading?: boolean;
};

const ORDER: TimeframeKey[] = ["1Y", "1MO", "1W", "1D", "1H", "30M", "15M", "5M", "1MIN"];

export function TimeframeMatrix({ analysis, loading }: Props) {
  const [selected, setSelected] = useState<TimeframeKey>("1D");

  if (!analysis) {
    return (
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="layers" size={16} />
            Nine timeframes
          </span>
        </div>
        <div className="panel-body">
          <p className="muted small">
            {loading ? "Loading multi-timeframe analysis…" : "No timeframe analysis loaded yet."}
          </p>
        </div>
      </section>
    );
  }

  const overall = analysis.long_term.overall;
  const detail: TimeframeAnalysis | undefined =
    selected === "1H"
      ? analysis.hourly
      : analysis.long_term.timeframes[selected];

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="layers" size={16} />
            Nine-timeframe matrix
          </span>
          <div className="panel-actions">
            {!analysis.data_quality.market_open && <span className="chip warn">Market closed</span>}
            <span className={`chip ${regimeTone(overall.regime)}`}>
              overall {regimeLabel(overall.regime)}
            </span>
            <span className="chip subtle">
              weighted score {overall.score == null ? "—" : overall.score}
            </span>
          </div>
        </div>
        <div className="panel-body">
          <div className="tf-table" role="table" aria-label="Timeframe summary">
            <div className="tf-head" role="row">
              <span>TF</span>
              <span>Responsibility</span>
              <span>Candles</span>
              <span>Status</span>
              <span>Regime</span>
              <span>Score</span>
            </div>
            {ORDER.map((key) => {
              const row = analysis.timeframes[key];
              if (!row) return null;
              const quality = analysis.data_quality.timeframes[key];
              const displayStatus = quality?.freshness ?? quality?.status ?? row.status;
              return (
                <button
                  key={key}
                  type="button"
                  role="row"
                  className={`tf-row${selected === key ? " active" : ""}`}
                  onClick={() => setSelected(key)}
                  title={quality?.reason ?? undefined}
                >
                  <span className="tf-key">{row.label}</span>
                  <span className="tf-duty">{row.responsibility}</span>
                  <span className="num">{formatInteger(row.rows)}</span>
                  <span className="tf-status-cell">
                    <span className={`chip ${statusTone(displayStatus)}`}>{displayStatus}</span>
                    <small className="tf-age">
                      {quality?.age_minutes == null
                        ? "age n/a"
                        : `${formatInteger(quality.age_minutes)}m`}
                    </small>
                  </span>
                  <span className={`tf-regime ${regimeTone(row.regime)}`}>{regimeLabel(row.regime)}</span>
                  <span className={`num ${scoreTone(row.score)}`}>
                    {row.score == null ? "—" : row.score}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="muted small timeframe-note">
            Weights for the long-term blend: 1D 40%, 1W 35%, 1Mo 15%, 1Y 10%. The blend is a
            descriptive regime score, not a probability. Intraday frames are derived by aggregating
            real 5m candles; no synthetic bars are created.
          </p>
          {analysis.data_quality.benchmark_ticker && (
            <p className="muted small timeframe-note">
              Benchmark: {analysis.data_quality.benchmark_ticker} ·{" "}
              {analysis.data_quality.benchmark_note ??
                "The benchmark instrument is explicitly identified."}
            </p>
          )}
          {analysis.data_quality.provider_errors &&
            Object.entries(analysis.data_quality.provider_errors).map(([key, value]) => (
              <p key={key} className="muted small timeframe-note">
                Provider error · {key}: {value}
              </p>
            ))}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="analysis" size={16} />
            {analysis.timeframes[selected]?.label ?? selected} detail
          </span>
          <span className="chip subtle">{analysis.timeframes[selected]?.responsibility}</span>
        </div>
        {(() => {
          const quality = analysis.data_quality.timeframes[selected];
          const row = analysis.timeframes[selected];
          return (
            <div className="tf-meta-strip">
              <span>
                <b>Status</b> {quality?.freshness ?? quality?.status ?? row?.status ?? "unknown"}
              </span>
              <span>
                <b>Last candle</b>{" "}
                {formatDateIst(quality?.last_candle_timestamp ?? quality?.end)}
              </span>
              <span>
                <b>Last data</b> {formatDateIst(quality?.last_data_timestamp)}
              </span>
              <span>
                <b>Age</b>{" "}
                {quality?.age_minutes == null
                  ? "n/a"
                  : `${formatInteger(quality.age_minutes)} min`}
              </span>
              <span>
                <b>Source</b> {quality?.source ?? row?.source ?? "n/a"}
              </span>
              <span>
                <b>Last update</b> {formatDateIst(quality?.fetched_at)}
              </span>
              <span>
                <b>Reason</b> {quality?.reason ?? "n/a"}
              </span>
            </div>
          );
        })()}
        <div className="panel-body">
          {!detail || detail.status !== "ok" ? (
            <div className="empty-chart compact">
              <strong>{detail?.status ?? "unavailable"}</strong>
              <p>
                {detail?.reason ??
                  "This timeframe is aggregated for context only; no independent indicator snapshot is computed."}
              </p>
            </div>
          ) : (
            <>
              <div className="indicator-grid">
                <Indicator label="Close" value={detail.close} />
                <Indicator label="RSI 14" value={detail.indicators?.rsi14} />
                <Indicator label="MACD hist" value={detail.indicators?.macd_histogram} digits={4} />
                <Indicator label="ADX 14" value={detail.indicators?.adx14} />
                <Indicator label="ATR 14" value={detail.indicators?.atr14} />
                <Indicator label="SMA 50" value={detail.indicators?.sma50} />
                <Indicator label="SMA 200" value={detail.indicators?.sma200} />
                <Indicator label="EMA 20" value={detail.indicators?.ema20} />
                <Indicator label="EMA 50" value={detail.indicators?.ema50} />
                <Indicator
                  label="Avg vol 20"
                  value={detail.indicators?.average_volume20}
                  digits={0}
                />
                <Indicator
                  label="Annualised vol"
                  value={
                    detail.indicators?.annualized_volatility == null
                      ? null
                      : detail.indicators.annualized_volatility * 100
                  }
                  suffix="%"
                />
                <Indicator label="DI+" value={detail.indicators?.plus_di} />
                <Indicator label="DI−" value={detail.indicators?.minus_di} />
              </div>

              {detail.structure && (
                <div className="structure-row">
                  <span className="evidence-title">Structure</span>
                  <span className={`chip ${statusTone(detail.structure.trend === "up" ? "ok" : "stale")}`}>
                    {detail.structure.label}
                  </span>
                  <span className="chip subtle">
                    HH {detail.structure.higher_highs ? "yes" : "no"} · HL{" "}
                    {detail.structure.higher_lows ? "yes" : "no"}
                  </span>
                  <span className="chip subtle">
                    LH {detail.structure.lower_highs ? "yes" : "no"} · LL{" "}
                    {detail.structure.lower_lows ? "yes" : "no"}
                  </span>
                  {detail.limited_history && (
                    <span className="chip warn">limited history: SMA200 unavailable</span>
                  )}
                </div>
              )}

              {detail.levels && detail.levels.length > 0 && (
                <div className="level-list">
                  <span className="evidence-title">Nearest S/R levels</span>
                  {detail.levels.slice(0, 8).map((level) => (
                    <span key={`${level.price}-${level.touches}`} className="level-pill">
                      <strong className="num">{formatNumber(level.price, 2)}</strong>
                      <small>
                        {level.kind ?? "level"} · {level.touches} touch
                        {level.touches === 1 ? "" : "es"}
                        {level.distance_pct != null ? ` · ${level.distance_pct}%` : ""}
                      </small>
                    </span>
                  ))}
                </div>
              )}

              {detail.components && (
                <div className="component-list">
                  <span className="evidence-title">Rule components</span>
                  {detail.components.map((component) => (
                    <div key={component.rule} className="component-row">
                      <span className={`dot ${component.met === true ? "up" : component.met === false ? "down" : "flat"}`} />
                      <span>{component.rule}</span>
                      <strong className={`num ${component.points > 0 ? "up" : component.points < 0 ? "down" : "muted"}`}>
                        {component.points > 0 ? "+" : ""}
                        {component.points}
                      </strong>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </section>
    </>
  );
}

function Indicator({
  label,
  value,
  digits = 2,
  suffix = "",
}: {
  label: string;
  value: number | null | undefined;
  digits?: number;
  suffix?: string;
}) {
  return (
    <div className="indicator-cell">
      <span>{label}</span>
      <strong className="num">
        {value == null ? "—" : `${formatNumber(value, digits)}${suffix}`}
      </strong>
    </div>
  );
}
