import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickData,
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  LineSeries,
  LineStyle,
  UTCTimestamp,
} from "lightweight-charts";
import { PredictionPoint, PredictionResponse } from "../api/client";
import { formatPrice } from "../utils/currency";
import {
  formatChartAxisTime,
  formatChartCrosshairTime,
  getMarketTimezone,
} from "../utils/timezone";

type Props = {
  prediction: PredictionResponse | null;
  ticker?: string;
  error?: string | null;
};

type CandleBar = CandlestickData<UTCTimestamp> & {
  volume: number | null;
};

function toCandleBars(points: PredictionPoint[] | undefined): CandleBar[] {
  if (!points || points.length === 0) return [];

  const byTime = new Map<number, CandleBar>();
  for (const p of points) {
    const ms = Date.parse(p.timestamp);
    if (!Number.isFinite(ms) || !Number.isFinite(p.close)) continue;

    const timeSec = Math.floor(ms / 1000);
    const close = p.close;
    const open = typeof p.open === "number" && Number.isFinite(p.open) ? p.open : close;
    const rawHigh = typeof p.high === "number" && Number.isFinite(p.high) ? p.high : close;
    const rawLow = typeof p.low === "number" && Number.isFinite(p.low) ? p.low : close;

    const high = Math.max(rawHigh, open, close);
    const low = Math.min(rawLow, open, close);
    const volume = typeof p.volume === "number" && Number.isFinite(p.volume) ? p.volume : null;

    byTime.set(timeSec, {
      time: timeSec as UTCTimestamp,
      open,
      high,
      low,
      close,
      volume,
    });
  }

  return Array.from(byTime.values()).sort((a, b) => Number(a.time) - Number(b.time));
}

export function PriceChart({ prediction, ticker, error }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const candles = useMemo(() => toCandleBars(prediction?.recent_prices), [prediction?.recent_prices]);
  const [hoveredBar, setHoveredBar] = useState<CandleBar | null>(null);

  const activeTicker = prediction?.ticker ?? ticker;
  const currency = prediction?.currency;
  const tz = useMemo(() => getMarketTimezone(activeTicker), [activeTicker]);

  useEffect(() => {
    setHoveredBar(null);
  }, [prediction]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || candles.length === 0) return;

    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#ffffff" },
        textColor: "#5d6b7c",
      },
      grid: {
        vertLines: { color: "#eef2f7" },
        horzLines: { color: "#eef2f7" },
      },
      rightPriceScale: {
        borderColor: "#dbe3ee",
      },
      timeScale: {
        borderColor: "#dbe3ee",
        rightOffset: 8,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: number) => formatChartAxisTime(time, tz),
      },
      localization: {
        timeFormatter: (time: number) => formatChartCrosshairTime(time, tz),
        priceFormatter: (price: number) => formatPrice(Number(price), currency),
      },
      crosshair: {
        vertLine: { color: "#94a3b8", labelBackgroundColor: "#132238" },
        horzLine: { color: "#94a3b8", labelBackgroundColor: "#132238" },
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#16a34a",
      downColor: "#dc2626",
      borderVisible: false,
      wickUpColor: "#16a34a",
      wickDownColor: "#dc2626",
    });

    candleSeries.setData(candles);

    const lastCandle = candles[candles.length - 1];
    const predictedClose = prediction?.predicted_close;
    const horizonMinutes = prediction?.horizon_minutes ?? 60;

    if (lastCandle && typeof predictedClose === "number" && Number.isFinite(predictedClose)) {
      candleSeries.createPriceLine({
        price: predictedClose,
        color: "#0f766e",
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `Pred (${horizonMinutes}m)`,
      });

      const targetTime = (Number(lastCandle.time) + horizonMinutes * 60) as UTCTimestamp;
      const predictionLine = chart.addSeries(LineSeries, {
        color: "#0f766e",
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        pointMarkersVisible: true,
        pointMarkersRadius: 4,
        priceLineVisible: false,
        lastValueVisible: false,
      });

      predictionLine.setData([
        { time: lastCandle.time, value: lastCandle.close },
        { time: targetTime, value: predictedClose },
      ]);

      createSeriesMarkers(predictionLine, [
        {
          time: targetTime,
          position: "aboveBar",
          color: "#0f766e",
          shape: "circle",
          text: `1h Pred ${formatPrice(predictedClose, currency)}`,
        },
      ]);
    }

    const barByTime = new Map<number, CandleBar>(candles.map((c) => [Number(c.time), c]));
    chart.subscribeCrosshairMove((param) => {
      if (!param.time || typeof param.time !== "number") {
        setHoveredBar(null);
        return;
      }
      setHoveredBar(barByTime.get(param.time) ?? null);
    });

    chart.timeScale().fitContent();

    return () => {
      chart.remove();
    };
  }, [candles, currency, prediction?.horizon_minutes, prediction?.predicted_close, tz]);

  const activeBar = hoveredBar ?? candles[candles.length - 1] ?? null;

  return (
    <div className="card chart">
      <div className="row wrap" style={{ justifyContent: "space-between", marginBottom: 10 }}>
        <h3 style={{ margin: 0 }}>Recent Price (5-min bars · {tz.label})</h3>
        {activeBar && (
          <div className="muted" style={{ fontSize: 12 }}>
            O: <strong>{formatPrice(activeBar.open, currency)}</strong>{" "}
            H: <strong>{formatPrice(activeBar.high, currency)}</strong>{" "}
            L: <strong>{formatPrice(activeBar.low, currency)}</strong>{" "}
            C: <strong>{formatPrice(activeBar.close, currency)}</strong>
            {activeBar.volume !== null && (
              <>
                {" "}Vol: <strong>{activeBar.volume.toLocaleString()}</strong>
              </>
            )}
          </div>
        )}
      </div>

      {candles.length === 0 ? (
        <div className="empty-chart">
          {prediction ? (
            <>No recent 5-minute bars are available for <strong>{prediction.ticker}</strong> (outside market hours or no intraday bars returned).</>
          ) : error ? (
            <>No recent 5-minute bars could be loaded for <strong>{activeTicker || "this ticker"}</strong>. Markets may be closed or Yahoo Finance returned no intraday data.</>
          ) : (
            <>No chart data yet.</>
          )}
        </div>
      ) : (
        <div ref={containerRef} style={{ width: "100%", height: 340 }} />
      )}

      <p className="muted" style={{ marginBottom: 0, marginTop: 10, fontSize: 12 }}>
        Candlesticks show 5-minute OHLC bars (green = up, red = down); dashed teal line and marker show the 1-hour-ahead predicted close. Times shown in {tz.marketHoursNote}.
      </p>
    </div>
  );
}
