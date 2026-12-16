import type { AnalysisResponse, TradingSetup } from "../api/client";
import {
  decisionTone,
  expiryState,
  formatDateIst,
  formatNumber,
  formatInteger,
  gateTone,
  regimeLabel,
  scoreTone,
} from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  analysis: AnalysisResponse | null;
  loading?: boolean;
  onPrefill?: (setup: TradingSetup, confluence: number) => void;
  onRefresh?: () => void;
};

const COMPONENT_LABELS: Record<string, { label: string; weight: number }> = {
  trend: { label: "Higher-timeframe trend", weight: 25 },
  hourly: { label: "1H candlestick evidence", weight: 20 },
  dependency: { label: "Market dependency", weight: 20 },
  setup: { label: "5m setup quality", weight: 20 },
  execution: { label: "1m execution", weight: 15 },
};

export function DecisionCard({ analysis, loading, onPrefill, onRefresh }: Props) {
  if (loading && !analysis) {
    return (
      <section className="panel decision-card">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="signal" size={16} />
            Decision engine
          </span>
          <span className="chip subtle">Loading</span>
        </div>
        <div className="panel-body">
          <div className="skeleton skeleton-hero" />
          <div className="skeleton skeleton-line" />
          <div className="skeleton skeleton-line" />
        </div>
      </section>
    );
  }

  if (!analysis) {
    return (
      <section className="panel decision-card">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="signal" size={16} />
            Decision engine
          </span>
        </div>
        <div className="panel-body">
          <p className="muted small">
            Analyze a symbol to build the nine-timeframe decision. No signal is shown without live
            evidence.
          </p>
        </div>
      </section>
    );
  }

  const decision = analysis.decision;
  const tone = decisionTone(decision.decision);
  const levels = decision.levels;
  const expiry = expiryState(decision.expires_at);

  return (
    <section className={`panel decision-card decision-${tone}`}>
      <div className="panel-head">
        <span className="panel-title">
          <Icon name="signal" size={16} />
          Decision engine
        </span>
        <div className="panel-actions">
          <span className={`chip ${analysis.market_open ? "up" : "subtle"}`}>
            {analysis.market_open ? "Market open" : "Market closed"}
          </span>
          {analysis.cache_hit && <span className="chip subtle">cached</span>}
          {onRefresh && (
            <button type="button" className="icon-btn sm" onClick={onRefresh} aria-label="Refresh analysis">
              <Icon name="refresh" size={14} />
            </button>
          )}
        </div>
      </div>

      <div className="panel-body decision-body">
        <div className="decision-hero">
          <div>
            <span className="decision-symbol">{analysis.ticker}</span>
            <span className="decision-price num">
              {analysis.price == null ? "—" : formatNumber(analysis.price, 2)}
            </span>
            <span className="decision-time">
              generated {formatDateIst(analysis.generated_at)} IST
            </span>
          </div>
          <div className={`decision-badge ${tone}`}>
            <strong>{decision.decision}</strong>
            <small>{decision.direction ? `${decision.direction} bias` : "no direction"}</small>
          </div>
        </div>

        <div className="decision-score">
          <div className="meter-head">
            <span>Confluence checklist</span>
            <strong className={scoreTone(decision.confluence_score)}>
              {decision.confluence_score}/100
            </strong>
          </div>
          <div className="meter-track">
            <span
              className={`meter-fill ${tone}`}
              style={{ width: `${Math.max(2, Math.min(100, decision.confluence_score))}%` }}
            />
          </div>
          <p>
            A transparent weighted checklist, not a probability. Confidence is{" "}
            <strong>{decision.confidence_status}</strong>
            {decision.confidence == null ? " — no percentage is claimed." : ` (${decision.confidence}%)`}
          </p>
        </div>

        {levels && (
          <div className="level-grid">
            <div>
              <span>Entry</span>
              <strong className="num">{formatNumber(levels.entry, 2)}</strong>
              <small>
                zone {formatNumber(levels.entry_zone?.[0], 2)}–{formatNumber(levels.entry_zone?.[1], 2)}
              </small>
            </div>
            <div>
              <span>Stop loss</span>
              <strong className="num down">{formatNumber(levels.stop_loss, 2)}</strong>
              <small>mandatory</small>
            </div>
            <div>
              <span>Target 1</span>
              <strong className="num up">{formatNumber(levels.target_1, 2)}</strong>
              <small>1.5R default</small>
            </div>
            <div>
              <span>Target 2</span>
              <strong className="num up">{formatNumber(levels.target_2, 2)}</strong>
              <small>2.5R default</small>
            </div>
            <div>
              <span>Risk / reward</span>
              <strong className="num">{formatNumber(levels.risk_reward, 2)}</strong>
              <small>min 1.5</small>
            </div>
            <div>
              <span>ATR (5m)</span>
              <strong className="num">{formatNumber(levels.atr14, 2)}</strong>
              <small>invalidation scale</small>
            </div>
          </div>
        )}

        <div className="decision-evidence">
          <div>
            <span className="evidence-title up">
              <Icon name="checkCircle" size={14} /> Evidence for
            </span>
            {decision.reasons_for.length === 0 ? (
              <p className="muted small">None — no gate has passed in favour of a trade.</p>
            ) : (
              <ul>
                {decision.reasons_for.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <span className="evidence-title down">
              <Icon name="alert" size={14} /> Evidence against / blockers
            </span>
            {decision.reasons_against.length === 0 ? (
              <p className="muted small">No blocking evidence recorded.</p>
            ) : (
              <ul>
                {decision.reasons_against.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="gate-list">
          <span className="evidence-title">Gates</span>
          {decision.gates.map((gate) => (
            <div key={gate.gate} className="gate-row">
              <span className={`chip ${gateTone(gate.status)}`}>{gate.status}</span>
              <div>
                <strong>{gate.gate.replace(/_/g, " ")}</strong>
                <small>{gate.detail}</small>
              </div>
            </div>
          ))}
        </div>

        <div className="score-breakdown">
          {Object.entries(decision.score_components).map(([key, value]) => {
            const meta = COMPONENT_LABELS[key] ?? { label: key, weight: 0 };
            return (
              <div key={key} className="score-row">
                <span>{meta.label}</span>
                <div className="score-track">
                  <span style={{ width: `${Math.round(value * 100)}%` }} />
                </div>
                <strong className="num">{Math.round(value * meta.weight)}</strong>
                <small>/{meta.weight}</small>
              </div>
            );
          })}
        </div>

        <dl className="decision-meta">
          <div>
            <dt>Higher-timeframe regime</dt>
            <dd>
              {regimeLabel(analysis.long_term.overall.regime)}{" "}
              <small>({analysis.long_term.overall.score ?? "—"})</small>
            </dd>
          </div>
          <div>
            <dt>1m execution bias</dt>
            <dd>{analysis.execution.bias ?? "unavailable"}</dd>
          </div>
          <div>
            <dt>Setup</dt>
            <dd>{decision.setup?.setup_type ?? "none"}</dd>
          </div>
          <div>
            <dt>Invalidation</dt>
            <dd>{decision.invalidation ?? "—"}</dd>
          </div>
          <div>
            <dt>Valid until</dt>
            <dd className={expiry.expired ? "down" : undefined}>{expiry.label}</dd>
          </div>
          <div>
            <dt>Data quality</dt>
            <dd className={analysis.data_quality.ok ? "up" : "down"}>
              {analysis.data_quality.ok ? "complete" : `${analysis.data_quality.issues.length} issue(s)`}
            </dd>
          </div>
        </dl>

        {decision.wait_trigger && (
          <p className="decision-trigger">
            <Icon name="clock" size={14} />
            {decision.wait_trigger}
          </p>
        )}

        {analysis.data_quality.issues.length > 0 && (
          <div className="quality-issues">
            <span className="evidence-title down">
              <Icon name="alert" size={14} /> Data quality issues
            </span>
            <ul>
              {analysis.data_quality.issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="decision-actions">
          {decision.setup && onPrefill && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onPrefill(decision.setup as TradingSetup, decision.confluence_score)}
              disabled={expiry.expired}
            >
              <Icon name="wallet" size={15} />
              Prefill paper order
            </button>
          )}
          <span className="chip subtle">
            <Icon name="shield" size={13} />
            Paper only · no broker execution
          </span>
        </div>

        <p className="source-note">
          <Icon name="database" size={14} />
          <span>
            {analysis.source.provider ?? "provider"} · daily source{" "}
            {analysis.source.daily ?? "unknown"}
            {analysis.source.delayed ? " (delayed)" : ""} · candles:{" "}
            {Object.values(analysis.timeframes)
              .map((tf) => `${tf.label} ${formatInteger(tf.rows)}`)
              .join(" · ")}
          </span>
        </p>
        <p className="disclaimer-inline">
          <Icon name="alert" size={13} />
          {analysis.disclaimer}
        </p>
      </div>
    </section>
  );
}
