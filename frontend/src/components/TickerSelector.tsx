import { useRef } from "react";

type Props = {
  value: string;
  loading: boolean;
  onChange: (v: string) => void;
  onSubmit: (nextTicker?: string) => void;
};

const TICKER_GROUPS = [
  {
    label: "US",
    tickers: ["AAPL", "MSFT", "GOOGL", "AMZN", "TSLA", "NVDA"],
  },
  {
    label: "India",
    tickers: ["RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS", "^NSEI"],
  },
];

export function TickerSelector({ value, loading, onChange, onSubmit }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const normalizedValue = value.trim().toUpperCase();

  return (
    <div className="card">
      <label className="label" htmlFor="ticker">Ticker</label>
      <form
        className="row wrap"
        onSubmit={(e) => {
          e.preventDefault();
          const current = (inputRef.current?.value ?? value).trim().toUpperCase();
          onChange(current);
          onSubmit(current);
        }}
      >
        <input
          ref={inputRef}
          id="ticker"
          className="input"
          value={value}
          onChange={(e) => onChange(e.target.value.toUpperCase())}
          placeholder="e.g. AAPL, RELIANCE.NS, ^NSEI"
          maxLength={15}
        />
        <button type="submit" className="btn" disabled={loading}>
          {loading ? "Loading..." : "Predict 1h Ahead"}
        </button>
      </form>
      <div className="ticker-groups">
        {TICKER_GROUPS.map((group) => (
          <div key={group.label} className="ticker-group">
            <span className="ticker-group-label">{group.label}</span>
            <div className="row wrap">
              {group.tickers.map((t) => {
                const isActive = normalizedValue === t;
                return (
                  <button
                    key={t}
                    type="button"
                    className={`btn secondary${isActive ? " active" : ""}`}
                    aria-pressed={isActive}
                    onClick={() => {
                      onChange(t);
                      onSubmit(t);
                    }}
                    disabled={loading}
                  >
                    {t}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="muted" style={{ margin: "10px 0 0", fontSize: 12 }}>
        Uses 5-minute intraday candles and returns a 1-hour-ahead close estimate (12 bars).
      </p>
    </div>
  );
}
