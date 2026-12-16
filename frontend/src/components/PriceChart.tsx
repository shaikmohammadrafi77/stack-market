import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickData,
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  LineStyle,
  UTCTimestamp,
} from "lightweight-charts";
import { PredictionPoint, PredictionResponse, TimeframeKey, api, type CandlesResponse } from "../api/client";
import { useLivePrice } from "../api/useLivePrice";
import { formatCompactNumber, formatIstClock, formatPct, formatSigned } from "../utils/format";
import { formatPrice } from "../utils/currency";
import { getTickerMeta } from "../utils/tickers";
import {
  formatChartAxisTime,
  formatChartCrosshairTime,
  getMarketTimezone,
} from "../utils/timezone";
import { Icon } from "./icons";
import { LiveDiagnostics } from "./LiveDiagnostics";

type Props = {
  prediction: PredictionResponse | null;
  ticker?: string;
  error?: string | null;
  loading?: boolean;
};

type CandleBar = CandlestickData<UTCTimestamp> & {
  volume: number | null;
};

type HoverState = {
  bar: CandleBar;
  x: number;
  y: number;
};

const TIMEFRAMES: { id: TimeframeKey; label: string }[] = [
  { id: "1MIN", label: "1m" },
  { id: "5M", label: "5m" },
  { id: "15M", label: "15m" },
  { id: "30M", label: "30m" },
  { id: "1H", label: "1H" },
  { id: "1D", label: "1D" },
  { id: "1W", label: "1W" },
  { id: "1MO", label: "1Mo" },
  { id: "1Y", label: "1Y" },
];

function toCandleBars(points: PredictionPoint[] | undefined): CandleBar[] {
  if (!points || points.length === 0) return [];

  const byTime = new Map<number, CandleBar>();
  for (const point of points) {
    const ms = Date.parse(point.timestamp);
    if (!Number.isFinite(ms) || !Number.isFinite(point.close)) continue;

    const timeSec = Math.floor(ms / 1000);
    const close = point.close;
    const open = typeof point.open === "number" && Number.isFinite(point.open) ? point.open : close;
    const rawHigh = typeof point.high === "number" && Number.isFinite(point.high) ? point.high : close;
    const rawLow = typeof point.low === "number" && Number.isFinite(point.low) ? point.low : close;

    byTime.set(timeSec, {
      time: timeSec as UTCTimestamp,
      open,
      high: Math.max(rawHigh, open, close),
      low: Math.min(rawLow, open, close),
      close,
      volume:
        typeof point.volume === "number" && Number.isFinite(point.volume) ? point.volume : null,
    });
  }

  return Array.from(byTime.values()).sort((a, b) => Number(a.time) - Number(b.time));
}

function toCandleBarsFromHistory(response: CandlesResponse | null): CandleBar[] {
  if (!response) return [];
  const byTime = new Map<number, CandleBar>();
  for (const candle of response.candles) {
    const ms = Date.parse(candle.timestamp);
    if (!Number.isFinite(ms) || !Number.isFinite(candle.close)) continue;
    const timeSec = Math.floor(ms / 1000);
    byTime.set(timeSec, {
      time: timeSec as UTCTimestamp,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
      volume: Number.isFinite(candle.volume) ? candle.volume : null,
    });
  }
  return Array.from(byTime.values()).sort((a, b) => Number(a.time) - Number(b.time));
}

function cssColor(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function withAlpha(color: string, alpha: number): string {
  const hex = color.trim();
  if (/^#[0-9a-f]{6}$/i.test(hex)) {
    const value = Math.round(Math.min(Math.max(alpha, 0), 1) * 255)
      .toString(16)
      .padStart(2, "0");
    return `${hex}${value}`;
  }
  return color;
}

export function PriceChart({ prediction, ticker, error, loading = false }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [timeframe, setTimeframe] = useState<TimeframeKey | null>(null);
  const [history, setHistory] = useState<CandlesResponse | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [hover, setHover] = useState<HoverState | null>(null);

  const activeTicker = prediction?.ticker ?? ticker;

  useEffect(() => {
    if (!activeTicker || !timeframe) {
      setHistory(null);
      setHistoryError(null);
      setHistoryLoading(false);
      return;
    }
    let cancelled = false;
    setHistoryLoading(true);
    setHistoryError(null);
    api
      .getCandles(activeTicker, timeframe, 300)
      .then((response) => {
        if (!cancelled) setHistory(response);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setHistory(null);
        setHistoryError(err instanceof Error ? err.message : "Historical candles unavailable.");
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeTicker, timeframe]);

  const candles = useMemo(
    () =>
      timeframe
        ? toCandleBarsFromHistory(history)
        : toCandleBars(prediction?.recent_prices),
    [timeframe, history, prediction?.recent_prices]
  );
  const meta = getTickerMeta(activeTicker);
  const currency = prediction?.currency;
  const tz = useMemo(() => getMarketTimezone(activeTicker), [activeTicker]);

  const lastBar = candles[candles.length - 1] ?? null;
  const firstBar = candles[0] ?? null;
  const displayBar = hover?.bar ?? lastBar;

  const lastPrice = lastBar?.close ?? prediction?.last_close ?? null;
  const windowChange =
    lastBar && firstBar ? lastBar.close - firstBar.close : null;
  const windowChangePct =
    lastBar && firstBar && firstBar.close !== 0
      ? ((lastBar.close - firstBar.close) / firstBar.close) * 100
      : null;
  const sessionHigh = candles.length ? Math.max(...candles.map((bar) => bar.high)) : null;
  const sessionLow = candles.length ? Math.min(...candles.map((bar) => bar.low)) : null;
  const hasVolume = candles.some((bar) => (bar.volume ?? 0) > 0);
  const totalVolume = candles.reduce((sum, bar) => sum + (bar.volume ?? 0), 0);

  const live = useLivePrice(activeTicker, { enabled: Boolean(activeTicker) });
  // Guard against placeholder values: never display a zero or NaN price.
  const liveQuote =
    live.quote && Number.isFinite(live.quote.ltp) && live.quote.ltp > 0 ? live.quote : null;
  const displayPrice = liveQuote ? liveQuote.ltp : lastPrice;
  const displayChange = liveQuote ? liveQuote.change : windowChange;
  const displayChangePct = liveQuote ? liveQuote.change_percent : windowChangePct;
  const displayDirection =
    displayChange == null ? "flat" : displayChange > 0 ? "up" : displayChange < 0 ? "down" : "flat";
  const liveClock = liveQuote ? formatIstClock(new Date(liveQuote.timestamp_ist)) : null;
  const latestHistorical = history?.candles[history.candles.length - 1] ?? null;
  const latestHistoricalIst = latestHistorical
    ? formatIstClock(new Date(latestHistorical.timestamp)).time
    : null;

  useEffect(() => {
    setHover(null);
  }, [prediction]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || candles.length === 0) return;

    const colors = {
      background: cssColor("--surface", "#0d141d"),
      text: cssColor("--muted", "#8494a8"),
      grid: cssColor("--chart-grid", "#16212e"),
      border: cssColor("--chart-border", "#1c2836"),
      up: cssColor("--up", "#22c55e"),
      down: cssColor("--down", "#f05252"),
      prediction: cssColor("--prediction", "#a78bfa"),
      crosshair: cssColor("--accent", "#4d8dff"),
      label: cssColor("--surface-3", "#16212e"),
    };

    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: colors.background },
        textColor: colors.text,
        fontFamily:
          "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.08, bottom: hasVolume ? 0.24 : 0.08 },
      },
      timeScale: {
        borderColor: colors.border,
        rightOffset: 6,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: number) => formatChartAxisTime(time, tz),
      },
      localization: {
        timeFormatter: (time: number) => formatChartCrosshairTime(time, tz),
        priceFormatter: (price: number) => formatPrice(Number(price), currency),
      },
      crosshair: {
        vertLine: {
          color: colors.crosshair,
          width: 1,
          labelBackgroundColor: colors.label,
        },
        horzLine: {
          color: colors.crosshair,
          width: 1,
          labelBackgroundColor: colors.label,
        },
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: colors.up,
      downColor: colors.down,
      borderVisible: false,
      wickUpColor: colors.up,
      wickDownColor: colors.down,
    });

    candleSeries.setData(candles);

    if (hasVolume) {
      const volumeSeries = chart.addSeries(HistogramSeries, {
        priceFormat: { type: "volume" },
        priceScaleId: "volume",
        lastValueVisible: false,
        priceLineVisible: false,
      });

      chart.priceScale("volume").applyOptions({
        scaleMargins: { top: 0.82, bottom: 0 },
      });

      volumeSeries.setData(
        candles
          .filter((bar) => bar.volume != null)
          .map((bar) => ({
            time: bar.time,
            value: bar.volume as number,
            color: withAlpha(bar.close >= bar.open ? colors.up : colors.down, 0.42),
          }))
      );
    }

    const predictedClose = prediction?.predicted_close;
    const horizonMinutes = prediction?.horizon_minutes ?? 60;

    if (lastBar && typeof predictedClose === "number" && Number.isFinite(predictedClose)) {
      candleSeries.createPriceLine({
        price: predictedClose,
        color: colors.prediction,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `AI ${horizonMinutes}m`,
      });

      const targetTime = (Number(lastBar.time) + horizonMinutes * 60) as UTCTimestamp;
      const predictionLine = chart.addSeries(LineSeries, {
        color: colors.prediction,
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        pointMarkersVisible: true,
        pointMarkersRadius: 3,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      predictionLine.setData([
        { time: lastBar.time, value: lastBar.close },
        { time: targetTime, value: predictedClose },
      ]);

      createSeriesMarkers(predictionLine, [
        {
          time: targetTime,
          position: "aboveBar",
          color: colors.prediction,
          shape: "circle",
          text: `1h ${formatPrice(predictedClose, currency)}`,
        },
      ]);
    }

    const barByTime = new Map<number, CandleBar>(candles.map((bar) => [Number(bar.time), bar]));
    chart.subscribeCrosshairMove((param) => {
      if (!param.time || typeof param.time !== "number" || !param.point) {
        setHover(null);
        return;
      }
      const bar = barByTime.get(param.time);
      if (!bar) {
        setHover(null);
        return;
      }
      setHover({ bar, x: param.point.x, y: param.point.y });
    });

    chart.timeScale().fitContent();

    return () => {
      chart.remove();
    };
  }, [candles, currency, hasVolume, prediction, tz]);

  const closeDirection = displayBar && displayBar.close >= displayBar.open ? "up" : "down";
  const tooltipLeft = hover
    ? Math.min(
        Math.max(hover.x, 110),
        Math.max((containerRef.current?.clientWidth ?? 0) - 110, 110)
      )
    : 0;

  return (
    <section className="panel chart-panel" aria-label="Price chart">
      <div className="chart-head">
        <div className="chart-ident">
          <span className="instrument-logo" aria-hidden="true">
            <Icon name="analysis" size={17} />
          </span>
          <div className="chart-ident-copy">
            <div className="chart-title-row">
              <h2>{meta.symbol}</h2>
              <span className="chip subtle">{meta.exchange}</span>
              {activeTicker && activeTicker !== meta.symbol && (
                <span className="chip subtle">{activeTicker}</span>
              )}
            </div>
            <p>
              {meta.name} · {tz.marketHoursNote}
            </p>
          </div>
        </div>

        <div className="chart-quote">
          <div className="chart-quote-main">
            <span className="chart-last">
              {displayPrice == null
                ? "—"
                : formatPrice(displayPrice, currency ?? liveQuote?.currency)}
            </span>
            {liveQuote && (
              <span
                className={`live-badge ${
                  live.stale || !liveQuote.market_open ? "is-closed" : "is-open"
                }`}
              >
                <span className="live-dot" aria-hidden="true" />
                {live.stale ? "STALE" : liveQuote.market_open ? "LIVE" : "CLOSED"}
              </span>
            )}
          </div>
          <span className={`change-chip ${displayDirection}`}>
            <Icon name={displayDirection === "down" ? "trendingDown" : "trendingUp"} size={13} />
            {displayChange == null
              ? "—"
              : `${formatSigned(displayChange)} (${formatPct(displayChangePct)})`}
          </span>
          {liveQuote && liveClock && (
            <span className="chart-live-meta">
              {liveQuote.market_open ? "Live" : "Last quote"} {liveClock.time} IST ·{" "}
              {live.source ?? "Upstox"}
              {live.connection !== "open" ? " · stream offline" : ""}
              {live.stale ? " · stale" : ""}
            </span>
          )}
        </div>

        <div className="chart-toolbar">
          <div className="range-group" role="group" aria-label="Chart timeframe">
            <button
              type="button"
              className={`range${timeframe === null ? " active" : ""}`}
              aria-pressed={timeframe === null}
              title="Live prediction window"
              onClick={() => setTimeframe(null)}
            >
              Live
            </button>
            {TIMEFRAMES.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`range${timeframe === item.id ? " active" : ""}`}
                aria-pressed={timeframe === item.id}
                title={`${item.label} historical candles from Upstox`}
                onClick={() => setTimeframe(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {timeframe && (
        <div className="chart-subbar" aria-live="polite">
          <span className="chip subtle">{timeframe} historical</span>
          {historyLoading && <span className="chip subtle">Loading…</span>}
          {historyError && <span className="chip subtle">Unavailable: {historyError}</span>}
          {history && !historyLoading && (
            <>
              <span className="chip subtle">{history.rows} candles</span>
              <span className="chip subtle">Latest {latestHistoricalIst} IST</span>
              <span className="chip subtle">
                {history.completed_rows} completed
                {history.forming_rows && history.forming_rows > 0 ? " · 1 forming" : ""}
              </span>
              <span className="chip subtle">
                {String(history.source?.provider ?? history.source?.daily ?? "upstox")}
              </span>
            </>
          )}
        </div>
      )}

      <LiveDiagnostics live={live} />

      {live.authError && (
        <div className="chart-live-alert is-auth" role="alert">
          <Icon name="alert" size={15} />
          <div>
            <strong>Upstox authentication required</strong>
            <p>{live.error}</p>
            <p>
              Set a valid <code>UPSTOX_ACCESS_TOKEN</code> in the project root <code>.env</code>{" "}
              (Analytics Token or OAuth access token), restart the backend, then reload this page.
            </p>
          </div>
        </div>
      )}

      {!live.authError && live.error && (
        <div className="chart-live-alert" role="status">
          <Icon name="alert" size={15} />
          <div>
            <strong>Live price unavailable</strong>
            <p>{live.error}</p>
            {liveQuote && (
              <p>
                Showing the last good quote from{" "}
                {formatIstClock(new Date(liveQuote.timestamp_ist)).time} IST.
              </p>
            )}
          </div>
        </div>
      )}

      <div className="chart-subbar">
        {displayBar ? (
          <div className="ohlc-row" aria-label="Open, high, low, close, volume">
            <span className="ohlc-item">
              <span className="ohlc-key">O</span>
              <span className="ohlc-value">{formatPrice(displayBar.open, currency)}</span>
            </span>
            <span className="ohlc-item">
              <span className="ohlc-key">H</span>
              <span className="ohlc-value">{formatPrice(displayBar.high, currency)}</span>
            </span>
            <span className="ohlc-item">
              <span className="ohlc-key">L</span>
              <span className="ohlc-value">{formatPrice(displayBar.low, currency)}</span>
            </span>
            <span className="ohlc-item">
              <span className="ohlc-key">C</span>
              <span className={`ohlc-value ${closeDirection}`}>
                {formatPrice(displayBar.close, currency)}
              </span>
            </span>
            {displayBar.volume != null && displayBar.volume > 0 && (
              <span className="ohlc-item">
                <span className="ohlc-key">VOL</span>
                <span className="ohlc-value">{formatCompactNumber(displayBar.volume)}</span>
              </span>
            )}
            <span className="ohlc-divider" aria-hidden="true" />
            <span className="ohlc-item">
              <span className="ohlc-key">Session H</span>
              <span className="ohlc-value">
                {sessionHigh == null ? "—" : formatPrice(sessionHigh, currency)}
              </span>
            </span>
            <span className="ohlc-item">
              <span className="ohlc-key">Session L</span>
              <span className="ohlc-value">
                {sessionLow == null ? "—" : formatPrice(sessionLow, currency)}
              </span>
            </span>
          </div>
        ) : (
          <span className="muted chart-head-empty">
            {loading ? "Loading bars…" : "No bars loaded"}
          </span>
        )}

        <span className="chip subtle chart-source">
          <Icon name="clock" size={12} />
          {candles.length} × 5m bars
        </span>
      </div>

      <div className="chart-body">
        {candles.length === 0 ? (
          <div className="empty-chart">
            <span className="empty-icon">
              <Icon name="analysis" size={22} />
            </span>
            {prediction ? (
              <>
                <strong>No intraday bars available</strong>
                <p>
                  The API returned no 5-minute candles for {prediction.ticker}. Markets may be
                  closed or the provider has no recent intraday data.
                </p>
              </>
            ) : error ? (
              <>
                <strong>Chart could not load</strong>
                <p>
                  No recent bars for {activeTicker || "this symbol"}. Markets may be closed or the
                  data provider returned no intraday data.
                </p>
              </>
            ) : loading ? (
              <>
                <strong className="pulse">Loading intraday data…</strong>
                <p>Fetching the latest 5-minute candles and the 1-hour forecast for {activeTicker}.</p>
              </>
            ) : (
              <>
                <strong>Waiting for market data</strong>
                <p>Select a symbol from the watchlist to load its chart.</p>
              </>
            )}
          </div>
        ) : (
          <>
            <div ref={containerRef} className="chart-canvas" />
            {hover && (
              <div
                className="chart-tooltip"
                style={{ left: tooltipLeft, top: Math.max(hover.y - 14, 64) }}
                role="status"
              >
                <span className="tooltip-time">
                  {formatChartCrosshairTime(Number(hover.bar.time), tz)}
                </span>
                <div className="tooltip-grid">
                  <span>O</span>
                  <strong>{formatPrice(hover.bar.open, currency)}</strong>
                  <span>H</span>
                  <strong>{formatPrice(hover.bar.high, currency)}</strong>
                  <span>L</span>
                  <strong>{formatPrice(hover.bar.low, currency)}</strong>
                  <span>C</span>
                  <strong className={hover.bar.close >= hover.bar.open ? "up" : "down"}>
                    {formatPrice(hover.bar.close, currency)}
                  </strong>
                  {hover.bar.volume != null && (
                    <>
                      <span>Vol</span>
                      <strong>{formatCompactNumber(hover.bar.volume)}</strong>
                    </>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-swatch up" /> Up candle
        </span>
        <span className="legend-item">
          <span className="legend-swatch down" /> Down candle
        </span>
        <span className="legend-item">
          <span className="legend-swatch prediction" /> AI 1-hour forecast
        </span>
        {hasVolume && (
          <span className="legend-item">
            <span className="legend-swatch volume" /> Volume ({formatCompactNumber(totalVolume)})
          </span>
        )}
        <span className="legend-note">
          Longer ranges require the historical price endpoint; this chart shows the intraday window
          returned by the prediction API.
        </span>
      </div>
    </section>
  );
}
