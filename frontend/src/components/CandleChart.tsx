import { useEffect, useRef } from "react";
import type { Candle } from "../api/client";
import { formatCompactNumber } from "../utils/format";

type Overlay = {
  entry?: number | null;
  stop?: number | null;
  target1?: number | null;
  target2?: number | null;
};

type Marker = {
  index: number;
  label: string;
  direction: string;
  status: string;
};

type Props = {
  candles: Candle[];
  levels?: number[];
  markers?: Marker[];
  overlay?: Overlay;
  height?: number;
  emptyLabel?: string;
};

const COLORS = {
  up: "#22c55e",
  down: "#f05252",
  grid: "#131d29",
  border: "#1a2635",
  text: "#8595aa",
  level: "#4d8dff",
  entry: "#6ea8ff",
  stop: "#f05252",
  target: "#22c55e",
  volume: "rgba(77, 141, 255, 0.24)",
};

export function CandleChart({
  candles,
  levels = [],
  markers = [],
  overlay,
  height = 360,
  emptyLabel = "No candles available for this timeframe.",
}: Props) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const draw = () => {
      const width = Math.max(320, wrap.clientWidth);
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      if (candles.length === 0) {
        ctx.fillStyle = COLORS.text;
        ctx.font = "12px Inter, system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(emptyLabel, width / 2, height / 2);
        return;
      }

      const padRight = 68;
      const padTop = 12;
      const padBottom = 8;
      const volumeHeight = Math.round((height - padTop - padBottom) * 0.2);
      const priceBottom = height - padBottom - volumeHeight - 10;
      const plotLeft = 6;
      const plotRight = width - padRight;
      const plotWidth = plotRight - plotLeft;

      const values: number[] = [];
      for (const candle of candles) {
        values.push(candle.low, candle.high);
      }
      for (const level of levels) if (Number.isFinite(level)) values.push(level);
      for (const key of ["entry", "stop", "target1", "target2"] as const) {
        const value = overlay?.[key];
        if (value != null && Number.isFinite(value)) values.push(value);
      }
      let min = Math.min(...values);
      let max = Math.max(...values);
      if (!Number.isFinite(min) || !Number.isFinite(max)) return;
      const span = max - min || Math.max(1, Math.abs(max) * 0.01);
      min -= span * 0.04;
      max += span * 0.04;

      const yFor = (value: number) =>
        padTop + ((max - value) / (max - min)) * (priceBottom - padTop);

      // Grid + price axis
      ctx.font = "10px JetBrains Mono, ui-monospace, monospace";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      for (let i = 0; i <= 4; i += 1) {
        const value = max - ((max - min) * i) / 4;
        const y = yFor(value);
        ctx.strokeStyle = COLORS.grid;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(plotLeft, y);
        ctx.lineTo(plotRight, y);
        ctx.stroke();
        ctx.fillStyle = COLORS.text;
        ctx.fillText(value.toFixed(2), plotRight + 6, y);
      }

      // Volume bars
      const maxVolume = Math.max(1, ...candles.map((candle) => candle.volume || 0));
      const slot = plotWidth / candles.length;
      const bodyWidth = Math.max(1, Math.min(14, slot * 0.62));
      const volumeTop = height - padBottom - volumeHeight;
      candles.forEach((candle, index) => {
        const x = plotLeft + slot * (index + 0.5);
        const barHeight = ((candle.volume || 0) / maxVolume) * volumeHeight;
        ctx.fillStyle = COLORS.volume;
        ctx.fillRect(x - bodyWidth / 2, height - padBottom - barHeight, bodyWidth, barHeight);
      });
      ctx.strokeStyle = COLORS.border;
      ctx.beginPath();
      ctx.moveTo(plotLeft, volumeTop - 4);
      ctx.lineTo(plotRight, volumeTop - 4);
      ctx.stroke();

      // Candles
      candles.forEach((candle, index) => {
        const x = plotLeft + slot * (index + 0.5);
        const up = candle.close >= candle.open;
        const color = up ? COLORS.up : COLORS.down;
        const highY = yFor(candle.high);
        const lowY = yFor(candle.low);
        const openY = yFor(candle.open);
        const closeY = yFor(candle.close);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, highY);
        ctx.lineTo(x, lowY);
        ctx.stroke();
        const top = Math.min(openY, closeY);
        const bodyHeight = Math.max(1, Math.abs(closeY - openY));
        ctx.fillStyle = color;
        ctx.fillRect(x - bodyWidth / 2, top, bodyWidth, bodyHeight);
      });

      // S/R levels
      const uniqueLevels = Array.from(new Set(levels.filter((value) => Number.isFinite(value))));
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      uniqueLevels.slice(0, 8).forEach((level) => {
        const y = yFor(level);
        ctx.strokeStyle = COLORS.level;
        ctx.beginPath();
        ctx.moveTo(plotLeft, y);
        ctx.lineTo(plotRight, y);
        ctx.stroke();
      });
      ctx.setLineDash([]);

      // Trade overlay
      const overlayLines: Array<[number | null | undefined, string, string]> = [
        [overlay?.entry, "entry", COLORS.entry],
        [overlay?.stop, "stop", COLORS.stop],
        [overlay?.target1, "T1", COLORS.target],
        [overlay?.target2, "T2", COLORS.target],
      ];
      ctx.textAlign = "left";
      for (const [value, label, color] of overlayLines) {
        if (value == null || !Number.isFinite(value)) continue;
        const y = yFor(value);
        ctx.setLineDash([2, 3]);
        ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.moveTo(plotLeft, y);
        ctx.lineTo(plotRight, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = color;
        ctx.fillText(label, plotLeft + 4, y - 6);
      }

      // Pattern markers
      markers.forEach((marker) => {
        if (marker.index < 0 || marker.index >= candles.length) return;
        const candle = candles[marker.index];
        const x = plotLeft + slot * (marker.index + 0.5);
        const bullish = marker.direction === "bullish";
        const neutral = marker.direction === "neutral";
        const y = neutral
          ? yFor(candle.high) - 8
          : bullish
            ? yFor(candle.low) + 8
            : yFor(candle.high) - 8;
        ctx.fillStyle = neutral ? "#f59e0b" : bullish ? COLORS.up : COLORS.down;
        ctx.beginPath();
        if (neutral) {
          ctx.moveTo(x, y - 4);
          ctx.lineTo(x + 4, y);
          ctx.lineTo(x, y + 4);
          ctx.lineTo(x - 4, y);
        } else if (bullish) {
          ctx.moveTo(x, y - 5);
          ctx.lineTo(x - 4, y + 3);
          ctx.lineTo(x + 4, y + 3);
        } else {
          ctx.moveTo(x, y + 5);
          ctx.lineTo(x - 4, y - 3);
          ctx.lineTo(x + 4, y - 3);
        }
        ctx.closePath();
        ctx.fill();
        if (marker.status !== "confirmed") {
          ctx.strokeStyle = "#0c131c";
          ctx.lineWidth = 1;
          ctx.stroke();
        }
      });

      // Last close line
      const last = candles[candles.length - 1];
      const lastY = yFor(last.close);
      ctx.setLineDash([6, 3]);
      ctx.strokeStyle = last.close >= last.open ? COLORS.up : COLORS.down;
      ctx.beginPath();
      ctx.moveTo(plotLeft, lastY);
      ctx.lineTo(plotRight, lastY);
      ctx.stroke();
      ctx.setLineDash([]);
    };

    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(wrap);
    return () => observer.disconnect();
  }, [candles, levels, markers, overlay, height, emptyLabel]);

  const last = candles[candles.length - 1];

  return (
    <div className="candle-chart" ref={wrapRef}>
      <canvas ref={canvasRef} role="img" aria-label="Candlestick and volume chart" />
      {last && (
        <div className="ohlc-row">
          <span className="ohlc-item">
            <span className="ohlc-key">O</span>
            <span className="ohlc-value num">{last.open.toFixed(2)}</span>
          </span>
          <span className="ohlc-divider" />
          <span className="ohlc-item">
            <span className="ohlc-key">H</span>
            <span className="ohlc-value num">{last.high.toFixed(2)}</span>
          </span>
          <span className="ohlc-divider" />
          <span className="ohlc-item">
            <span className="ohlc-key">L</span>
            <span className="ohlc-value num">{last.low.toFixed(2)}</span>
          </span>
          <span className="ohlc-divider" />
          <span className="ohlc-item">
            <span className="ohlc-key">C</span>
            <span className="ohlc-value num">{last.close.toFixed(2)}</span>
          </span>
          <span className="ohlc-divider" />
          <span className="ohlc-item">
            <span className="ohlc-key">V</span>
            <span className="ohlc-value num">{formatCompactNumber(last.volume)}</span>
          </span>
        </div>
      )}
    </div>
  );
}
