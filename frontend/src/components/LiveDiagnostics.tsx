import type { LivePriceState } from "../api/useLivePrice";

type Props = {
  live: LivePriceState;
};

function formatMs(value: number | null): string {
  return value == null ? "—" : `${Math.round(value)} ms`;
}

function formatClock(ms: number | null): string {
  if (ms == null) return "—";
  return new Date(ms).toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour12: false,
  });
}

function formatIst(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = Date.parse(iso);
  if (!Number.isFinite(parsed)) return "—";
  return new Date(parsed).toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour12: false,
  });
}

/**
 * Latency and connection diagnostics for the live Upstox feed.
 *
 * Clock-dependent numbers are labelled; nothing here claims to be faster than
 * the Upstox platform.
 */
export function LiveDiagnostics({ live }: Props) {
  const connection = live.connection.toUpperCase();
  const quote = live.quote;

  return (
    <details className="chart-subbar" open>
      <summary>Live feed diagnostics</summary>
      <div className="ohlc-row" aria-label="Live feed diagnostics">
        <span className="chip subtle">WS {connection}</span>
        <span className="chip subtle">Source {live.source ?? "—"}</span>
        <span className="chip subtle">Reconnects {live.reconnectCount}</span>
        <span className="chip subtle">{live.restFallback ? "REST fallback active" : "WS primary"}</span>
        <span className="chip subtle">{live.stale ? "STALE" : "FRESH"}</span>
        <span className="chip subtle">{quote?.market_open ? "Market open" : "Market closed"}</span>
      </div>
      <div className="ohlc-row" aria-label="Live latency diagnostics">
        <span className="chip subtle">
          Latest tick {formatIst(quote?.timestamp_utc)} IST
        </span>
        <span className="chip subtle">Tick age {formatMs(live.tickAgeMs)}</span>
        <span className="chip subtle">Clock skew {formatMs(live.clockSkewMs)}</span>
        <span className="chip subtle">Delivery {formatMs(live.deliveryLatencyMs)}</span>
        <span className="chip subtle">Last update {formatClock(live.lastUpdatedAt)} IST</span>
        <span className="chip subtle">LTP {quote ? quote.ltp : "—"}</span>
      </div>
      <p className="chart-live-meta">
        Tick age is exchange-trade time to receipt. Clock skew is local receipt time minus
        exchange trade time (negative means this machine&apos;s clock is behind). Delivery is
        browser receipt minus backend send time and depends on both machines&apos; clocks.
        Comparisons with the Upstox platform can differ because of exchange feed distribution,
        network latency, timestamp definitions and platform processing.
      </p>
      <details>
        <summary>Manual comparison procedure</summary>
        <ol>
          <li>Open the Upstox platform and this dashboard side by side on the same network.</li>
          <li>Watch one liquid instrument (for example RELIANCE) on both screens.</li>
          <li>
            Note the tick age and delivery values above at the moment a trade prints; repeat at
            least ten times.
          </li>
          <li>
            Compare distributions (median and worst case), not single ticks. Upstox may show
            exchange timestamps while this dashboard shows receipt time.
          </li>
          <li>Repeat during a busy and a quiet period; network and exchange load matter.</li>
        </ol>
      </details>
    </details>
  );
}
