import { useEffect, useMemo, useState } from "react";
import { formatPct, formatSigned } from "../utils/format";
import { formatPrice } from "../utils/currency";
import { getTickerMeta } from "../utils/tickers";
import type { QuoteInfo } from "../utils/quotes";
import { Icon } from "./icons";
import { Sparkline } from "./Sparkline";

type Filter = "all" | "india" | "us";

type Props = {
  value: string;
  loading: boolean;
  quotes: Record<string, QuoteInfo>;
  onSelect: (ticker: string) => void;
  className?: string;
};

export type TickerGroup = {
  label: string;
  region: "india" | "us";
  tickers: string[];
};

export const TICKER_GROUPS: TickerGroup[] = [
  {
    label: "India",
    region: "india",
    tickers: ["RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS", "^NSEI"],
  },
  {
    label: "United States",
    region: "us",
    tickers: ["AAPL", "MSFT", "GOOGL", "AMZN", "TSLA", "NVDA"],
  },
];

export const WATCHLIST_TICKERS = TICKER_GROUPS.flatMap((group) => group.tickers);

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "india", label: "India" },
  { id: "us", label: "US" },
];

export function TickerSelector({ value, loading, quotes, onSelect, className = "" }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const [draft, setDraft] = useState(value);

  useEffect(() => setDraft(value), [value]);

  const groups = useMemo(
    () => TICKER_GROUPS.filter((group) => filter === "all" || group.region === filter),
    [filter]
  );

  const submit = () => {
    const next = draft.trim().toUpperCase();
    if (!next || loading) return;
    onSelect(next);
    setDraft(next);
  };

  return (
    <section className={`panel watchlist-panel ${className}`} aria-label="Stock watchlist">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="watchlist" size={15} />
          Watchlist
          <span className="chip subtle">{WATCHLIST_TICKERS.length}</span>
        </div>
        <div className="tabs mini" role="tablist" aria-label="Watchlist region">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={filter === item.id}
              className={`tab${filter === item.id ? " active" : ""}`}
              onClick={() => setFilter(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="watch-table">
        <div className="watch-head" aria-hidden="true">
          <span>Symbol</span>
          <span className="num">Last</span>
          <span className="num">Change</span>
          <span className="num">Trend</span>
        </div>

        {groups.map((group) => (
          <div key={group.label} className="watch-group">
            <div className="watch-group-head">
              <span>{group.label}</span>
              <span>{group.region === "india" ? "NSE / BSE" : "NASDAQ"}</span>
            </div>

            {group.tickers.map((ticker) => {
              const meta = getTickerMeta(ticker);
              const quote = quotes[ticker];
              const change = quote?.changePct ?? null;
              const direction = change == null ? "flat" : change >= 0 ? "up" : "down";
              const active = value.trim().toUpperCase() === ticker;

              return (
                <button
                  key={ticker}
                  type="button"
                  className={`watch-row${active ? " active" : ""}`}
                  aria-pressed={active}
                  disabled={loading}
                  onClick={() => onSelect(ticker)}
                  title={`Open ${ticker}`}
                >
                  <span className="watch-symbol">
                    <strong>{meta.symbol}</strong>
                    <small>
                      {meta.name} · {meta.exchange}
                    </small>
                  </span>
                  <span className="watch-price num">
                    {quote ? formatPrice(quote.last, quote.currency) : "—"}
                  </span>
                  <span className={`watch-change num ${direction}`}>
                    <strong>{quote ? formatSigned(quote.change) : "—"}</strong>
                    <small>{quote ? formatPct(change) : "—"}</small>
                  </span>
                  <span className="watch-spark">
                    {quote ? (
                      <Sparkline
                        values={quote.spark}
                        tone={direction === "flat" ? "accent" : direction}
                        width={72}
                        height={26}
                        strokeWidth={1.7}
                      />
                    ) : (
                      <span className="skeleton-line" />
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        ))}
      </div>

      <form
        className="watch-add"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Icon name="plus" size={15} className="watch-add-icon" />
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value.toUpperCase())}
          placeholder="Add symbol — AAPL, INFY.NS, ^NSEI"
          maxLength={15}
          aria-label="Add or load a ticker symbol"
          autoComplete="off"
          spellCheck={false}
        />
        <button type="submit" className="btn btn-primary btn-sm" disabled={loading || !draft.trim()}>
          {loading ? "Loading" : "Load"}
        </button>
      </form>
    </section>
  );
}
