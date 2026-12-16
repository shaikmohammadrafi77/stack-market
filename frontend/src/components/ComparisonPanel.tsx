import { formatPct } from "../utils/format";
import { formatPrice } from "../utils/currency";
import { getTickerMeta } from "../utils/tickers";
import type { QuoteInfo } from "../utils/quotes";
import { Icon } from "./icons";
import { Sparkline } from "./Sparkline";

type Props = {
  ticker: string;
  quotes: Record<string, QuoteInfo>;
  onSelect: (ticker: string) => void;
  className?: string;
};

export function ComparisonPanel({ ticker, quotes, onSelect, className = "" }: Props) {
  const selected = ticker.trim().toUpperCase();
  const benchmarkTicker = selected === "^NSEI" ? "^BSESN" : "^NSEI";
  const current = quotes[selected];
  const benchmark = quotes[benchmarkTicker];
  const spread =
    current?.changePct != null && benchmark?.changePct != null
      ? current.changePct - benchmark.changePct
      : null;
  const spreadTone = spread == null ? "flat" : spread >= 0 ? "up" : "down";

  const card = (symbol: string, quote: QuoteInfo | undefined, label: string) => {
    const meta = getTickerMeta(symbol);
    const direction =
      quote?.changePct == null ? "flat" : quote.changePct >= 0 ? "up" : "down";

    return (
      <button
        type="button"
        className={`compare-card${symbol === selected ? " active" : ""}`}
        onClick={() => onSelect(symbol)}
        title={`Open ${symbol}`}
      >
        <span className="compare-head">
          <span>
            <strong>{meta.symbol}</strong>
            <small>{label}</small>
          </span>
          <span className={`change-chip ${direction}`}>
            {quote ? formatPct(quote.changePct) : "—"}
          </span>
        </span>
        <span className="compare-price">
          {quote ? formatPrice(quote.last, quote.currency) : "—"}
        </span>
        <Sparkline
          values={quote?.spark ?? []}
          tone={direction === "flat" ? "accent" : direction}
          width={180}
          height={34}
          className="compare-spark"
        />
      </button>
    );
  };

  return (
    <section className={`panel comparison-panel ${className}`} aria-label="Benchmark comparison">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="layers" size={15} />
          Benchmark Comparison
        </div>
        <span className="chip subtle">Intraday window</span>
      </div>

      <div className="panel-body compare-body">
        <div className="compare-grid">
          {card(selected, current, "Selected")}
          <div className="compare-spread">
            <span className="compare-spread-label">Relative performance</span>
            <strong className={spreadTone}>
              {spread == null ? "—" : `${spread >= 0 ? "+" : ""}${spread.toFixed(2)} pp`}
            </strong>
            <small>
              {getTickerMeta(selected).symbol} vs {getTickerMeta(benchmarkTicker).symbol}
            </small>
          </div>
          {card(benchmarkTicker, benchmark, "Benchmark")}
        </div>
        <p className="compare-note">
          Spread compares each symbol's change across the intraday window returned by the API — not
          a close-to-close session comparison.
        </p>
      </div>
    </section>
  );
}
