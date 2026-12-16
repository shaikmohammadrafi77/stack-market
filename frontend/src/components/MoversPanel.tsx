import { formatPct } from "../utils/format";
import { getTickerMeta } from "../utils/tickers";
import type { QuoteInfo } from "../utils/quotes";
import { Icon } from "./icons";
import { Sparkline } from "./Sparkline";

type Props = {
  quotes: Record<string, QuoteInfo>;
  onSelect: (ticker: string) => void;
  className?: string;
};

type Mover = {
  ticker: string;
  quote: QuoteInfo;
  changePct: number;
};

export function MoversPanel({ quotes, onSelect, className = "" }: Props) {
  const movers: Mover[] = Object.entries(quotes)
    .map(([ticker, quote]) => ({ ticker, quote, changePct: quote.changePct }))
    .filter((item): item is Mover => item.changePct != null && Number.isFinite(item.changePct))
    .sort((a, b) => b.changePct - a.changePct);

  const gainers = movers.filter((item) => item.changePct > 0).slice(0, 4);
  const losers = movers
    .filter((item) => item.changePct < 0)
    .slice(-4)
    .reverse();

  const renderRows = (rows: Mover[], tone: "up" | "down", emptyLabel: string) =>
    rows.length === 0 ? (
      <p className="muted small mover-empty">{movers.length === 0 ? "Awaiting quotes" : emptyLabel}</p>
    ) : (
      rows.map(({ ticker, quote, changePct }) => {
        const meta = getTickerMeta(ticker);
        return (
          <button
            key={`${tone}-${ticker}`}
            type="button"
            className="mover-row"
            onClick={() => onSelect(ticker)}
            title={`Open ${ticker}`}
          >
            <span className="mover-symbol">
              <strong>{meta.symbol}</strong>
              <small>{meta.exchange}</small>
            </span>
            <span className="mover-spark">
              <Sparkline values={quote.spark} tone={tone} width={56} height={22} strokeWidth={1.6} />
            </span>
            <span className={`mover-change ${tone}`}>{formatPct(changePct)}</span>
          </button>
        );
      })
    );

  return (
    <section className={`panel movers-panel ${className}`} aria-label="Top gainers and losers">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="trendingUp" size={15} />
          Top Movers
        </div>
        <span className="chip subtle">Intraday</span>
      </div>
      <div className="panel-body movers-body">
        <div className="mover-col">
          <div className="mover-col-head">
            <span>
              <Icon name="trendingUp" size={13} /> Gainers
            </span>
            <span>{gainers.length}</span>
          </div>
          {renderRows(gainers, "up", "No advancing symbols")}
        </div>
        <div className="mover-col">
          <div className="mover-col-head">
            <span>
              <Icon name="trendingDown" size={13} /> Losers
            </span>
            <span>{losers.length}</span>
          </div>
          {renderRows(losers, "down", "No declining symbols")}
        </div>
      </div>
    </section>
  );
}
