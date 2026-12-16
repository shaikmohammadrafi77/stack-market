import { useEffect, useState } from "react";
import { Icon } from "./icons";

type Props = {
  value: string;
  loading?: boolean;
  onSubmit: (ticker: string) => void;
  onRefresh?: () => void;
  hint?: string;
};

const QUICK = ["^NSEI", "RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS", "ICICIBANK.NS"];

export function SymbolBar({ value, loading, onSubmit, onRefresh, hint }: Props) {
  const [draft, setDraft] = useState(value);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  return (
    <div className="symbol-bar">
      <form
        className="symbol-form"
        onSubmit={(event) => {
          event.preventDefault();
          const next = draft.trim().toUpperCase();
          if (next) onSubmit(next);
        }}
      >
        <Icon name="search" size={15} />
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Ticker, e.g. RELIANCE.NS or ^NSEI"
          aria-label="Symbol to analyze"
        />
        <button type="submit" className="btn btn-sm btn-primary" disabled={loading}>
          {loading ? "Analyzing…" : "Analyze"}
        </button>
      </form>
      <div className="symbol-quick">
        {QUICK.map((ticker) => (
          <button
            key={ticker}
            type="button"
            className={`chip subtle interactive${ticker === value ? " up" : ""}`}
            onClick={() => onSubmit(ticker)}
          >
            {ticker}
          </button>
        ))}
        {onRefresh && (
          <button type="button" className="chip subtle interactive" onClick={onRefresh} disabled={loading}>
            <Icon name="refresh" size={12} className={loading ? "spin" : ""} /> Refresh
          </button>
        )}
        {hint && <span className="muted small">{hint}</span>}
      </div>
    </div>
  );
}
