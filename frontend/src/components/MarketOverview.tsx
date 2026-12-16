import { formatCompactNumber, formatPct } from "../utils/format";
import { formatPrice } from "../utils/currency";
import { aggregateVolume, marketBreadth, volumeSeries, type QuoteInfo } from "../utils/quotes";
import { Icon, type IconName } from "./icons";
import { Sparkline } from "./Sparkline";

type Props = {
  quotes: Record<string, QuoteInfo>;
  onSelect: (ticker: string) => void;
  compactHeading?: boolean;
};

type KpiProps = {
  label: string;
  icon: IconName;
  value: string;
  changeLabel: string;
  direction: "up" | "down" | "flat";
  spark: number[];
  footer: string;
  onClick?: () => void;
  active?: boolean;
};

function KpiCard({
  label,
  icon,
  value,
  changeLabel,
  direction,
  spark,
  footer,
  onClick,
  active,
}: KpiProps) {
  const content = (
    <>
      <div className="kpi-head">
        <span className="kpi-label">
          <span className="kpi-icon">
            <Icon name={icon} size={15} />
          </span>
          {label}
        </span>
        <span className={`change-chip ${direction}`}>{changeLabel}</span>
      </div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-foot">
        <span className="kpi-note">{footer}</span>
        <Sparkline values={spark} tone={direction === "flat" ? "accent" : direction} width={92} height={30} />
      </div>
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        className={`kpi-card interactive${active ? " active" : ""}`}
        onClick={onClick}
        title={`Load ${label}`}
      >
        {content}
      </button>
    );
  }

  return <div className="kpi-card">{content}</div>;
}

export function MarketOverview({ quotes, onSelect, compactHeading = false }: Props) {
  const nifty = quotes["^NSEI"];
  const sensex = quotes["^BSESN"];
  const breadth = marketBreadth(quotes);
  const totalVolume = aggregateVolume(quotes);
  const volumePoints = volumeSeries(quotes);
  const changes = Object.values(quotes)
    .map((quote) => quote.changePct)
    .filter((value): value is number => value != null && Number.isFinite(value));

  const sentiment =
    breadth.advancingPct == null
      ? "—"
      : breadth.advancingPct >= 60
      ? "Bullish"
      : breadth.advancingPct <= 40
      ? "Bearish"
      : "Neutral";
  const sentimentTone: "up" | "down" | "flat" =
    breadth.advancingPct == null
      ? "flat"
      : breadth.advancingPct >= 60
      ? "up"
      : breadth.advancingPct <= 40
      ? "down"
      : "flat";

  return (
    <section className="overview-section" aria-label="Market overview">
      {!compactHeading && (
        <div className="section-head">
          <div>
            <h2>Market Overview</h2>
            <p>Derived from the latest prediction responses for each tracked symbol.</p>
          </div>
          <span className="chip subtle">
            <Icon name="clock" size={13} /> 2-hour intraday window
          </span>
        </div>
      )}

      <div className="kpi-grid">
        <KpiCard
          label="NIFTY 50"
          icon="overview"
          value={nifty ? formatPrice(nifty.last, nifty.currency) : "—"}
          changeLabel={nifty ? formatPct(nifty.changePct) : "—"}
          direction={
            nifty?.changePct == null ? "flat" : nifty.changePct >= 0 ? "up" : "down"
          }
          spark={nifty?.spark ?? []}
          footer="NSE · 5-minute candles"
          onClick={() => onSelect("^NSEI")}
        />
        <KpiCard
          label="SENSEX"
          icon="overview"
          value={sensex ? formatPrice(sensex.last, sensex.currency) : "—"}
          changeLabel={sensex ? formatPct(sensex.changePct) : "—"}
          direction={
            sensex?.changePct == null ? "flat" : sensex.changePct >= 0 ? "up" : "down"
          }
          spark={sensex?.spark ?? []}
          footer="BSE · 5-minute candles"
          onClick={() => onSelect("^BSESN")}
        />
        <KpiCard
          label="Total Market Volume"
          icon="database"
          value={totalVolume == null ? "—" : formatCompactNumber(totalVolume)}
          changeLabel={`${volumePoints.length} symbols`}
          direction="flat"
          spark={volumePoints}
          footer="Intraday volume across watchlist"
        />
        <KpiCard
          label="Market Sentiment"
          icon="globe"
          value={sentiment}
          changeLabel={breadth.total ? `${breadth.advancing}/${breadth.total}` : "—"}
          direction={sentimentTone}
          spark={changes}
          footer={
            breadth.total
              ? `${breadth.advancing} advancing · ${breadth.declining} declining`
              : "Awaiting quotes"
          }
        />
      </div>
    </section>
  );
}
