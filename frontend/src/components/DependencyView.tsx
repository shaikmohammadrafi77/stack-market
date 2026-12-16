import type { AnalysisResponse, DependencyEntry } from "../api/client";
import {
  formatInteger,
  formatNumber,
  relativeTone,
  statusTone,
  regimeLabel,
} from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  analysis: AnalysisResponse | null;
  loading?: boolean;
  sector: string;
  onSectorChange: (sector: string) => void;
};

const SECTORS: Array<{ value: string; label: string }> = [
  { value: "", label: "None (NIFTY 50 only)" },
  { value: "^NSEBANK", label: "Bank Nifty" },
  { value: "^CNXIT", label: "Nifty IT" },
  { value: "^CNXAUTO", label: "Nifty Auto" },
  { value: "^CNXPHARMA", label: "Nifty Pharma" },
  { value: "^CNXFMCG", label: "Nifty FMCG" },
  { value: "^CNXMETAL", label: "Nifty Metal" },
  { value: "^CNXENERGY", label: "Nifty Energy" },
  { value: "^CNXREALTY", label: "Nifty Realty" },
];

export function DependencyView({ analysis, loading, sector, onSectorChange }: Props) {
  if (!analysis) {
    return (
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="globe" size={16} />
            Market dependency
          </span>
        </div>
        <div className="panel-body">
          <p className="muted small">
            {loading ? "Comparing the stock with NIFTY 50…" : "No dependency data loaded yet."}
          </p>
        </div>
      </section>
    );
  }

  const dependency = analysis.dependency;
  const overall = dependency.overall;
  const timeframes = ["30M", "15M"].map((key) => ({
    key,
    entry: dependency.timeframes[key],
  }));

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="globe" size={16} />
            Dependency vs NIFTY 50
          </span>
          <div className="panel-actions">
            <label className="inline-select">
              <span>Sector benchmark</span>
              <select value={sector} onChange={(event) => onSectorChange(event.target.value)}>
                {SECTORS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <span className={`chip ${overall.available ? "up" : "down"}`}>
              {overall.available ? "aligned" : "unavailable"}
            </span>
          </div>
        </div>
        <div className="panel-body">
          {!overall.available ? (
            <div className="quality-issues">
              <span className="evidence-title down">
                <Icon name="alert" size={14} /> Benchmark unavailable
              </span>
              <p>{overall.reason ?? "Benchmark data is unavailable, so no dependency conclusion is made."}</p>
              <p className="muted small">
                The decision engine treats missing benchmark data as a hard blocker and returns NO
                TRADE rather than assuming a relationship.
              </p>
            </div>
          ) : (
            <>
              <div className="dependency-hero">
                <div>
                  <span>Relative strength</span>
                  <strong className={`num ${relativeTone(overall.relative_label)}`}>
                    {formatNumber(overall.relative_strength_pct, 2)}%
                  </strong>
                  <small>{overall.relative_label}</small>
                </div>
                <div>
                  <span>Average correlation</span>
                  <strong className="num">{formatNumber(overall.average_correlation, 2)}</strong>
                  <small>{overall.correlation_strength} co-movement</small>
                </div>
                <div>
                  <span>Trend alignment</span>
                  <strong className="num">
                    {formatInteger(overall.trend_aligned_timeframes)} / {timeframes.length}
                  </strong>
                  <small>timeframes aligned with the index</small>
                </div>
                <div>
                  <span>Sector</span>
                  <strong>{dependency.sector_name ?? "not selected"}</strong>
                  <small>verified NSE index alias only</small>
                </div>
              </div>
              <p className="dependency-interpretation">
                <Icon name="overview" size={14} />
                {overall.interpretation ?? dependency.note}
              </p>
            </>
          )}
        </div>
      </section>

      <div className="dependency-grid">
        {timeframes.map(({ key, entry }) => (
          <section key={key} className="panel">
            <div className="panel-head">
              <span className="panel-title">
                <Icon name="layers" size={16} />
                {key === "30M" ? "30-minute" : "15-minute"} dependency
              </span>
              <span className={`chip ${entry?.available ? "up" : "down"}`}>
                {entry?.available ? "available" : "unavailable"}
              </span>
            </div>
            <div className="panel-body">
              {!entry || !entry.available ? (
                <p className="muted small">{entry?.reason ?? "No aligned benchmark bars."}</p>
              ) : (
                <DependencyTable entry={entry} />
              )}
            </div>
          </section>
        ))}
      </div>

      {dependency.breadth && (
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="grid" size={16} />
              Scanner breadth context
            </span>
          </div>
          <div className="panel-body">
            <pre className="json-block">{JSON.stringify(dependency.breadth, null, 2)}</pre>
          </div>
        </section>
      )}

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="shield" size={16} />
            Interpretation rules
          </span>
          <span className="chip warn">correlation ≠ causation</span>
        </div>
        <div className="panel-body">
          <ul className="rule-list">
            <li>Relative strength is the stock's return minus NIFTY 50's return over the lookback.</li>
            <li>
              A long setup is downgraded when the stock is underperforming with moderate or strong
              correlation; a short setup is downgraded when it is outperforming.
            </li>
            <li>Correlation describes co-movement only. It can change by regime and does not imply cause.</li>
            <li>Breadth is calculated only over the symbols actually scanned, never extrapolated.</li>
          </ul>
        </div>
      </section>
    </>
  );
}

function DependencyTable({ entry }: { entry: DependencyEntry }) {
  return (
    <div className="dependency-table">
      <Row label="Aligned bars" value={formatInteger(entry.bars_aligned)} />
      <Row
        label="Relative strength"
        value={`${formatNumber(entry.relative_strength_pct, 2)}%`}
        tone={relativeTone(entry.relative_label)}
      />
      <Row label="Label" value={entry.relative_label ?? "—"} tone={relativeTone(entry.relative_label)} />
      <Row label="Correlation" value={formatNumber(entry.correlation, 2)} />
      <Row label="Correlation strength" value={entry.correlation_strength ?? "—"} />
      <Row label="Beta" value={formatNumber(entry.beta, 2)} />
      <Row
        label="Stock bias"
        value={regimeLabel(entry.stock_bias)}
        tone={statusTone(entry.stock_bias === "up" ? "ok" : "stale")}
      />
      <Row
        label="Benchmark bias"
        value={regimeLabel(entry.benchmark_bias)}
        tone={statusTone(entry.benchmark_bias === "up" ? "ok" : "stale")}
      />
      <Row
        label="Trend aligned"
        value={entry.trend_aligned ? "yes" : "no"}
        tone={entry.trend_aligned ? "up" : "flat"}
      />
      <Row label="Volume ratio" value={`${formatNumber(entry.volume_ratio, 2)}×`} />
      <Row
        label="Volume state"
        value={entry.volume_expanding ? "expanding" : "not expanding"}
        tone={entry.volume_expanding ? "up" : "flat"}
      />
      <Row
        label="Price-volume divergence"
        value={entry.price_volume_divergence?.replace(/_/g, " ") ?? "none"}
        tone={entry.price_volume_divergence ? "warn" : "flat"}
      />
    </div>
  );
}

function Row({
  label,
  value,
  tone = "flat",
}: {
  label: string;
  value: string;
  tone?: "up" | "down" | "warn" | "flat";
}) {
  return (
    <div className="dependency-row">
      <span>{label}</span>
      <strong className={`num ${tone}`}>{value}</strong>
    </div>
  );
}
