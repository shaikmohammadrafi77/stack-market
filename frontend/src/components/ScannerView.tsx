import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  ApiError,
  type ScannerItem,
  type ScannerResponse,
  type UniverseResponse,
} from "../api/client";
import { formatNumber, decisionTone, regimeLabel, regimeTone } from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  activeTicker: string;
  onSelectTicker: (ticker: string) => void;
};

type DecisionFilter = "all" | "BUY" | "SELL" | "WAIT" | "NO TRADE";

export function ScannerView({ activeTicker, onSelectTicker }: Props) {
  const [scan, setScan] = useState<ScannerResponse | null>(null);
  const [universe, setUniverse] = useState<UniverseResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [maxSymbols, setMaxSymbols] = useState(12);
  const [workers, setWorkers] = useState(3);
  const [filter, setFilter] = useState<DecisionFilter>("all");
  const [query, setQuery] = useState("");
  const started = useRef(false);

  const run = async (symbols = maxSymbols, pool = workers) => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.getScanner(50, symbols, pool);
      setScan(result);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(
          err.status === 401
            ? "Provider authentication required. Set a valid access token before scanning."
            : err.status === 503
              ? `Universe unavailable: ${err.detail}`
              : err.detail
        );
      } else {
        setError(err instanceof Error ? err.message : "Scan failed.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api.getUniverse().then(setUniverse).catch(() => setUniverse(null));
    void run(12, 3);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const items = useMemo(() => {
    const list = scan?.items ?? [];
    const byDecision = filter === "all" ? list : list.filter((item) => item.decision === filter);
    const text = query.trim().toUpperCase();
    if (!text) return byDecision;
    return byDecision.filter(
      (item) => item.symbol.includes(text) || item.name.toUpperCase().includes(text)
    );
  }, [scan, filter, query]);

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="search" size={16} />
            NIFTY 50 scanner
          </span>
          <div className="panel-actions">
            <span className="chip subtle">
              {scan ? `${scan.scanned}/${scan.universe_count} scanned` : "not scanned"}
            </span>
            {scan?.partial && <span className="chip warn">partial result</span>}
          </div>
        </div>
        <div className="panel-body">
          <div className="scanner-controls">
            <label className="inline-select">
              <span>Symbols</span>
              <select
                value={maxSymbols}
                onChange={(event) => setMaxSymbols(Number(event.target.value))}
              >
                {[6, 12, 25, 50].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline-select">
              <span>Parallel workers</span>
              <select value={workers} onChange={(event) => setWorkers(Number(event.target.value))}>
                {[1, 2, 3, 4].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline-select grow">
              <span>Filter</span>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Symbol or company"
              />
            </label>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void run()}
              disabled={loading}
            >
              <Icon name="refresh" size={15} className={loading ? "spin" : ""} />
              {loading ? "Scanning…" : "Run scan"}
            </button>
          </div>

          {error && (
            <div className="error-strip" role="alert">
              <Icon name="alert" size={16} />
              <span>{error}</span>
            </div>
          )}

          {scan && (
            <div className="scanner-summary">
              <div className="summary-card">
                <span>Universe source</span>
                <strong className="small">{scan.as_of_note}</strong>
                <small title={scan.universe_source}>
                  {scan.universe_source.length > 64
                    ? `${scan.universe_source.slice(0, 64)}…`
                    : scan.universe_source}
                </small>
              </div>
              <div className="summary-card">
                <span>Scan coverage</span>
                <strong className="num">
                  {scan.scanned}/{scan.universe_count}
                </strong>
                <small>{scan.failures.length} failure(s)</small>
              </div>
              <div className="summary-card">
                <span>Breadth above EMA20</span>
                <strong className="num">{formatNumber(scan.breadth.above_ema20_pct, 1)}%</strong>
                <small>{scan.breadth.note}</small>
              </div>
              <div className="summary-card">
                <span>Decision mix</span>
                <div className="decision-counts">
                  {Object.entries(scan.decision_counts).map(([decision, count]) => (
                    <span key={decision} className={`chip ${decisionTone(decision)}`}>
                      {decision} {count}
                    </span>
                  ))}
                </div>
                <small>Ranking is confluence, not probability</small>
              </div>
            </div>
          )}

          <div className="tabs">
            {(["all", "BUY", "SELL", "WAIT", "NO TRADE"] as const).map((value) => (
              <button
                key={value}
                type="button"
                className={`tab${filter === value ? " active" : ""}`}
                onClick={() => setFilter(value)}
              >
                {value}
                {scan && value !== "all" ? ` · ${scan.decision_counts[value] ?? 0}` : ""}
              </button>
            ))}
          </div>

          {loading && !scan ? (
            <div className="scanner-loading">
              <div className="skeleton skeleton-line" />
              <div className="skeleton skeleton-line" />
              <div className="skeleton skeleton-line" />
            </div>
          ) : items.length === 0 ? (
            <div className="empty-chart compact">
              <strong>No matches</strong>
              <p>
                {scan
                  ? "No scanned symbol matches this filter. Try a different decision filter."
                  : "Run a scan to fetch the current NIFTY 50 constituents and analyze them."}
              </p>
            </div>
          ) : (
            <div className="scanner-table" role="table" aria-label="Scanner results">
              <div className="scanner-head" role="row">
                <span>#</span>
                <span>Symbol</span>
                <span>Price</span>
                <span>Decision</span>
                <span>Score</span>
                <span>1D regime</span>
                <span>RS vs NIFTY</span>
                <span>Setup</span>
                <span>R:R</span>
                <span>Vol</span>
              </div>
              {items.map((item, index) => (
                <ScannerRow
                  key={item.symbol}
                  index={index + 1}
                  item={item}
                  active={item.ticker === activeTicker}
                  onSelect={() => onSelectTicker(item.ticker)}
                />
              ))}
            </div>
          )}

          {scan?.failures.length ? (
            <div className="quality-issues">
              <span className="evidence-title down">
                <Icon name="alert" size={14} /> Symbols that failed
              </span>
              <ul>
                {scan.failures.map((failure) => (
                  <li key={failure.symbol}>
                    <strong>{failure.symbol}</strong> — {failure.error}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <p className="muted small">{scan?.note ?? "Scans are bounded for latency and rate limits."}</p>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="database" size={16} />
            Current constituent list
          </span>
          <span className="chip subtle">
            {universe ? `${universe.count} symbols` : "fetching…"}
          </span>
        </div>
        <div className="panel-body">
          {universe ? (
            <>
              <p className="muted small">
                Fetched {new Date(universe.fetched_at).toLocaleString()} · {universe.as_of}
              </p>
              <div className="universe-chips">
                {universe.items.map((item) => (
                  <button
                    key={item.symbol}
                    type="button"
                    className="chip subtle interactive"
                    title={`${item.name} · ${item.industry}`}
                    onClick={() => onSelectTicker(item.ticker)}
                  >
                    {item.symbol}
                  </button>
                ))}
              </div>
            </>
          ) : (
            <p className="muted small">
              The live NSE constituent list could not be loaded. The scanner will report the failure
              instead of falling back to a stale hard-coded list.
            </p>
          )}
        </div>
      </section>
    </>
  );
}

function ScannerRow({
  index,
  item,
  active,
  onSelect,
}: {
  index: number;
  item: ScannerItem;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="row"
      className={`scanner-row${active ? " active" : ""}`}
      onClick={onSelect}
      title={[...item.reasons, ...item.blockers].join(" · ") || item.name}
    >
      <span className="num muted">{index}</span>
      <span className="scanner-symbol">
        <strong>{item.symbol}</strong>
        <small>{item.name}</small>
      </span>
      <span className="num">{item.price == null ? "—" : formatNumber(item.price, 2)}</span>
      <span>
        <span className={`chip ${decisionTone(item.decision)}`}>{item.decision}</span>
        {!item.data_quality_ok && <span className="chip warn">data</span>}
      </span>
      <span className="num">{item.confluence_score ?? "—"}</span>
      <span className={`small ${regimeTone(item.regime_1d)}`}>
        {regimeLabel(item.regime_1d)}
        {item.trend_1d != null ? ` (${item.trend_1d})` : ""}
      </span>
      <span className={`small ${item.relative_strength === "outperforming" ? "up" : item.relative_strength === "underperforming" ? "down" : "muted"}`}>
        {item.relative_strength ?? "—"}
        {item.relative_strength_pct != null ? ` ${formatNumber(item.relative_strength_pct, 1)}%` : ""}
      </span>
      <span className="small">{item.setup_type ?? "—"}</span>
      <span className="num">{item.risk_reward == null ? "—" : formatNumber(item.risk_reward, 2)}</span>
      <span className="num">{item.volume_ratio == null ? "—" : `${formatNumber(item.volume_ratio, 2)}×`}</span>
    </button>
  );
}
