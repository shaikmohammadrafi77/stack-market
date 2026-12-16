import { useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import type { Candle } from "../api/client";

export type DrawTool =
  | "cursor"
  | "trendline"
  | "horizontal"
  | "vertical"
  | "ray"
  | "rectangle"
  | "channel"
  | "fibonacci"
  | "text"
  | "brush"
  | "eraser";

type Point = { index: number; price: number };

type Drawing = {
  id: string;
  tool: DrawTool;
  points: Point[];
  color: string;
  text?: string;
};

type Draft = Drawing & { preview?: Point };

type Props = {
  candles: Candle[];
  levels?: number[];
  overlay?: { entry?: number | null; stop?: number | null; target1?: number | null; target2?: number | null };
  markers?: Array<{ index: number; label: string; direction: string; status: string }>;
  drawingsKey: string;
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
  drawing: "#f5b544",
  draft: "#a78bfa",
  crosshair: "#5d6c80",
  volume: "rgba(77, 141, 255, 0.24)",
};

const TOOLS: Array<{ id: DrawTool; label: string; title: string }> = [
  { id: "cursor", label: "↖", title: "Cursor / pan" },
  { id: "trendline", label: "╱", title: "Trendline (2 points)" },
  { id: "horizontal", label: "―", title: "Horizontal line (1 point)" },
  { id: "vertical", label: "│", title: "Vertical line (1 point)" },
  { id: "ray", label: "➚", title: "Ray (2 points)" },
  { id: "rectangle", label: "▭", title: "Rectangle (2 points)" },
  { id: "channel", label: "∥", title: "Parallel channel (3 points)" },
  { id: "fibonacci", label: "fib", title: "Fibonacci retracement (2 points)" },
  { id: "text", label: "T", title: "Text annotation (1 point)" },
  { id: "brush", label: "✎", title: "Freehand brush (drag)" },
  { id: "eraser", label: "⌫", title: "Eraser (click a drawing)" },
];

const REQUIRED_POINTS: Record<DrawTool, number> = {
  cursor: 0,
  eraser: 0,
  brush: 0,
  horizontal: 1,
  vertical: 1,
  text: 1,
  trendline: 2,
  ray: 2,
  rectangle: 2,
  fibonacci: 2,
  channel: 3,
};

function newId(): string {
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function DrawingChart({
  candles,
  levels = [],
  overlay,
  markers = [],
  drawingsKey,
  height = 420,
  emptyLabel = "No candles available for this timeframe.",
}: Props) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const mapRef = useRef({
    plotLeft: 6,
    plotRight: 0,
    padTop: 12,
    priceBottom: 0,
    min: 0,
    max: 1,
    slot: 1,
    startIndex: 0,
  });
  const dragRef = useRef<{
    mode: "pan" | "brush" | "none";
    startX: number;
    startY: number;
    startEnd: number;
  } | null>(null);

  const [tool, setTool] = useState<DrawTool>("cursor");
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [undoStack, setUndoStack] = useState<Drawing[][]>([]);
  const [redoStack, setRedoStack] = useState<Drawing[][]>([]);
  const [locked, setLocked] = useState(false);
  const [visible, setVisible] = useState(true);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);
  const [bars, setBars] = useState(120);
  const [endIndex, setEndIndex] = useState(0);

  const total = candles.length;
  const visibleBars = Math.max(20, Math.min(bars, Math.max(total, 20)));
  const startIndex = Math.max(0, endIndex - visibleBars + 1);

  useEffect(() => {
    if (total === 0) {
      setEndIndex(0);
      return;
    }
    setEndIndex(total - 1);
    setBars((previous) => (previous > total ? total : previous));
  }, [total]);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(`chart-drawings:${drawingsKey}`);
      setDrawings(raw ? (JSON.parse(raw) as Drawing[]) : []);
    } catch {
      setDrawings([]);
    }
    setUndoStack([]);
    setRedoStack([]);
    setDraft(null);
  }, [drawingsKey]);

  useEffect(() => {
    try {
      window.localStorage.setItem(`chart-drawings:${drawingsKey}`, JSON.stringify(drawings));
    } catch {
      // Storage can be unavailable; drawing still works for this session.
    }
  }, [drawings, drawingsKey]);

  const commit = (drawing: Drawing) => {
    setUndoStack((previous) => [...previous.slice(-49), drawings]);
    setRedoStack([]);
    setDrawings((previous) => [...previous, drawing]);
    setDraft(null);
  };

  const undo = () => {
    setUndoStack((previous) => {
      if (!previous.length) return previous;
      const last = previous[previous.length - 1];
      setRedoStack((redo) => [...redo, drawings]);
      setDrawings(last);
      return previous.slice(0, -1);
    });
  };

  const redo = () => {
    setRedoStack((previous) => {
      if (!previous.length) return previous;
      const last = previous[previous.length - 1];
      setUndoStack((undo) => [...undo, drawings]);
      setDrawings(last);
      return previous.slice(0, -1);
    });
  };

  const pointFromEvent = (event: ReactPointerEvent<HTMLCanvasElement>): Point | null => {
    const map = mapRef.current;
    if (!total) return null;
    const rect = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const index = clamp(
      Math.round((x - map.plotLeft) / map.slot - 0.5) + map.startIndex,
      0,
      total - 1
    );
    const priceSpan = map.max - map.min || 1;
    const price =
      map.max - ((y - map.padTop) / Math.max(1, map.priceBottom - map.padTop)) * priceSpan;
    return { index, price };
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = pointFromEvent(event);
    if (!point) return;
    const rect = event.currentTarget.getBoundingClientRect();

    if (tool === "cursor") {
      dragRef.current = {
        mode: "pan",
        startX: event.clientX - rect.left,
        startY: event.clientY - rect.top,
        startEnd: endIndex,
      };
      return;
    }
    if (locked) return;
    if (tool === "eraser") {
      const map = mapRef.current;
      const targetX = event.clientX - rect.left;
      const targetY = event.clientY - rect.top;
      const remaining = drawings.filter((drawing) => {
        const point = drawing.points[0];
        if (!point) return true;
        const x = map.plotLeft + (point.index - map.startIndex + 0.5) * map.slot;
        const y =
          map.padTop +
          ((map.max - point.price) / (map.max - map.min || 1)) * (map.priceBottom - map.padTop);
        return Math.hypot(x - targetX, y - targetY) > 18;
      });
      if (remaining.length !== drawings.length) {
        setUndoStack((previous) => [...previous, drawings]);
        setRedoStack([]);
        setDrawings(remaining);
      }
      return;
    }
    if (tool === "brush") {
      dragRef.current = { mode: "brush", startX: 0, startY: 0, startEnd: endIndex };
      setDraft({ id: newId(), tool, points: [point], color: COLORS.drawing });
      return;
    }
    if (tool === "text") {
      const text = window.prompt("Annotation text");
      if (text && text.trim()) {
        commit({ id: newId(), tool, points: [point], color: COLORS.drawing, text: text.trim() });
      }
      return;
    }
    const required = REQUIRED_POINTS[tool];
    if (required === 1) {
      commit({ id: newId(), tool, points: [point], color: COLORS.drawing });
      return;
    }
    const points = draft && draft.tool === tool ? [...draft.points, point] : [point];
    if (points.length >= required) {
      setUndoStack((stack) => [...stack, drawings]);
      setRedoStack([]);
      setDrawings((current) => [
        ...current,
        { id: newId(), tool, points, color: COLORS.drawing },
      ]);
      setDraft(null);
    } else {
      setDraft({ id: draft?.id ?? newId(), tool, points, color: COLORS.draft });
    }
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    setHover({ x, y });
    const point = pointFromEvent(event);
    const drag = dragRef.current;
    if (!point) return;

    if (drag?.mode === "pan") {
      const map = mapRef.current;
      const delta = Math.round((x - drag.startX) / Math.max(map.slot, 1));
      setEndIndex(clamp(drag.startEnd - delta, Math.min(visibleBars, total) - 1, total - 1));
      return;
    }
    if (drag?.mode === "brush" && draft) {
      setDraft((previous) =>
        previous ? { ...previous, points: [...previous.points, point] } : previous
      );
      return;
    }
    if (draft) {
      setDraft((previous) => (previous ? { ...previous, preview: point } : previous));
    }
  };

  const onPointerUp = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (drag?.mode === "brush" && draft && draft.points.length > 1) {
      commit(draft);
    }
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setBars((previous) =>
        clamp(previous + (event.deltaY > 0 ? 12 : -12), 20, Math.max(total, 20))
      );
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [total]);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const draw = () => {
      const width = Math.max(360, wrap.clientWidth);
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      if (!total) {
        ctx.fillStyle = COLORS.text;
        ctx.font = "12px Inter, system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(emptyLabel, width / 2, height / 2);
        return;
      }

      const padRight = 74;
      const padTop = 12;
      const padBottom = 8;
      const volumeHeight = Math.round((height - padTop - padBottom) * 0.18);
      const priceBottom = height - padBottom - volumeHeight - 12;
      const plotLeft = 6;
      const plotRight = width - padRight;
      const plotWidth = plotRight - plotLeft;
      const shown = candles.slice(startIndex, endIndex + 1);
      const slot = plotWidth / Math.max(shown.length, 1);

      const values: number[] = [];
      shown.forEach((candle) => values.push(candle.low, candle.high));
      levels.forEach((level) => {
        if (Number.isFinite(level)) values.push(level);
      });
      (["entry", "stop", "target1", "target2"] as const).forEach((key) => {
        const value = overlay?.[key];
        if (value != null && Number.isFinite(value)) values.push(value);
      });
      let min = Math.min(...values);
      let max = Math.max(...values);
      if (!Number.isFinite(min) || !Number.isFinite(max)) return;
      const span = max - min || Math.max(1, Math.abs(max) * 0.01);
      min -= span * 0.05;
      max += span * 0.05;

      mapRef.current = {
        plotLeft,
        plotRight,
        padTop,
        priceBottom,
        min,
        max,
        slot,
        startIndex,
      };

      const yFor = (value: number) =>
        padTop + ((max - value) / (max - min)) * (priceBottom - padTop);
      const xFor = (index: number) => plotLeft + (index - startIndex + 0.5) * slot;

      // Grid and price axis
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

      // Volume
      const maxVolume = Math.max(1, ...shown.map((candle) => candle.volume || 0));
      const bodyWidth = Math.max(1, Math.min(14, slot * 0.62));
      const volumeTop = height - padBottom - volumeHeight;
      shown.forEach((candle, offset) => {
        const x = plotLeft + slot * (offset + 0.5);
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
      shown.forEach((candle, offset) => {
        const x = plotLeft + slot * (offset + 0.5);
        const color = candle.close >= candle.open ? COLORS.up : COLORS.down;
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, yFor(candle.high));
        ctx.lineTo(x, yFor(candle.low));
        ctx.stroke();
        const top = Math.min(yFor(candle.open), yFor(candle.close));
        const bodyHeight = Math.max(1, Math.abs(yFor(candle.close) - yFor(candle.open)));
        ctx.fillStyle = color;
        ctx.fillRect(x - bodyWidth / 2, top, bodyWidth, bodyHeight);
      });

      // S/R levels
      ctx.setLineDash([4, 4]);
      Array.from(new Set(levels.filter((value) => Number.isFinite(value))))
        .slice(0, 10)
        .forEach((level) => {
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
      overlayLines.forEach(([value, label, color]) => {
        if (value == null || !Number.isFinite(value)) return;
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
      });

      // Pattern markers
      markers.forEach((marker) => {
        if (marker.index < startIndex || marker.index > endIndex) return;
        const candle = candles[marker.index];
        if (!candle) return;
        const x = xFor(marker.index);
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
      });

      // Drawings
      const renderDrawing = (drawing: Drawing, isDraft = false) => {
        if (!visible && !isDraft) return;
        const points = drawing.points;
        if (!points.length) return;
        ctx.strokeStyle = drawing.color;
        ctx.fillStyle = isDraft ? "rgba(167,139,250,0.08)" : "rgba(245,181,68,0.07)";
        ctx.lineWidth = isDraft ? 1 : 1.5;
        ctx.setLineDash(isDraft ? [4, 3] : []);
        const p = points.map((point) => ({ x: xFor(point.index), y: yFor(point.price) }));

        if (drawing.tool === "horizontal") {
          ctx.beginPath();
          ctx.moveTo(plotLeft, p[0].y);
          ctx.lineTo(plotRight, p[0].y);
          ctx.stroke();
          ctx.fillStyle = drawing.color;
          ctx.fillText(points[0].price.toFixed(2), plotLeft + 4, p[0].y - 5);
        } else if (drawing.tool === "vertical") {
          ctx.beginPath();
          ctx.moveTo(p[0].x, padTop);
          ctx.lineTo(p[0].x, priceBottom);
          ctx.stroke();
        } else if (drawing.tool === "text") {
          ctx.fillStyle = drawing.color;
          ctx.font = "12px Inter, system-ui, sans-serif";
          ctx.fillText(drawing.text ?? "text", p[0].x + 4, p[0].y - 4);
        } else if (drawing.tool === "brush") {
          ctx.beginPath();
          p.forEach((point, index) => {
            if (index === 0) ctx.moveTo(point.x, point.y);
            else ctx.lineTo(point.x, point.y);
          });
          ctx.stroke();
        } else if (drawing.tool === "ray" && p.length >= 2) {
          const dx = p[1].x - p[0].x || 1;
          const dy = p[1].y - p[0].y;
          const factor = (plotRight - p[0].x) / dx;
          ctx.beginPath();
          ctx.moveTo(p[0].x, p[0].y);
          ctx.lineTo(p[0].x + dx * factor, p[0].y + dy * factor);
          ctx.stroke();
        } else if (drawing.tool === "rectangle" && p.length >= 2) {
          const x = Math.min(p[0].x, p[1].x);
          const y = Math.min(p[0].y, p[1].y);
          const w = Math.abs(p[1].x - p[0].x);
          const h = Math.abs(p[1].y - p[0].y);
          ctx.fillRect(x, y, w, h);
          ctx.strokeRect(x, y, w, h);
        } else if (drawing.tool === "channel" && p.length >= 2) {
          ctx.beginPath();
          ctx.moveTo(p[0].x, p[0].y);
          ctx.lineTo(p[1].x, p[1].y);
          ctx.stroke();
          if (p[2]) {
            const offset = p[2].y - (p[0].y + ((p[1].y - p[0].y) * (p[2].x - p[0].x)) / Math.max(p[1].x - p[0].x, 1));
            ctx.beginPath();
            ctx.moveTo(p[0].x, p[0].y + offset);
            ctx.lineTo(p[1].x, p[1].y + offset);
            ctx.stroke();
            ctx.fillStyle = "rgba(245,181,68,0.05)";
            ctx.beginPath();
            ctx.moveTo(p[0].x, p[0].y);
            ctx.lineTo(p[1].x, p[1].y);
            ctx.lineTo(p[1].x, p[1].y + offset);
            ctx.lineTo(p[0].x, p[0].y + offset);
            ctx.closePath();
            ctx.fill();
          }
        } else if (drawing.tool === "fibonacci" && p.length >= 2) {
          const ratios = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
          ratios.forEach((ratio) => {
            const y = p[0].y + (p[1].y - p[0].y) * ratio;
            ctx.beginPath();
            ctx.moveTo(Math.min(p[0].x, p[1].x), y);
            ctx.lineTo(Math.max(p[0].x, p[1].x), y);
            ctx.stroke();
            ctx.fillStyle = drawing.color;
            ctx.font = "9px JetBrains Mono, monospace";
            ctx.fillText(`${(ratio * 100).toFixed(1)}%`, Math.max(p[0].x, p[1].x) + 4, y);
          });
        } else if (p.length >= 2) {
          ctx.beginPath();
          ctx.moveTo(p[0].x, p[0].y);
          ctx.lineTo(p[1].x, p[1].y);
          ctx.stroke();
        }
        ctx.setLineDash([]);
      };

      drawings.forEach((drawing) => renderDrawing(drawing));
      if (draft) {
        const previewPoints = draft.preview
          ? [...draft.points, draft.preview]
          : draft.points;
        renderDrawing({ ...draft, points: previewPoints }, true);
      }

      // Crosshair
      if (hover) {
        ctx.strokeStyle = COLORS.crosshair;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(hover.x, padTop);
        ctx.lineTo(hover.x, priceBottom);
        ctx.moveTo(plotLeft, hover.y);
        ctx.lineTo(plotRight, hover.y);
        ctx.stroke();
        ctx.setLineDash([]);
        const price =
          max - ((hover.y - padTop) / Math.max(1, priceBottom - padTop)) * (max - min);
        ctx.fillStyle = "#101a25";
        ctx.fillRect(plotRight, hover.y - 8, padRight, 16);
        ctx.fillStyle = COLORS.text;
        ctx.textAlign = "left";
        ctx.fillText(price.toFixed(2), plotRight + 6, hover.y);
      }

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
  }, [
    candles,
    levels,
    markers,
    overlay,
    drawings,
    draft,
    hover,
    visible,
    height,
    emptyLabel,
    startIndex,
    endIndex,
    total,
  ]);

  const shown = useMemo(
    () => candles.slice(startIndex, endIndex + 1),
    [candles, startIndex, endIndex]
  );
  const last = shown[shown.length - 1];

  return (
    <div className="drawing-chart">
      <div className="drawing-toolbar">
        {TOOLS.map((item) => (
          <button
            key={item.id}
            type="button"
            title={item.title}
            className={tool === item.id ? "draw-tool active" : "draw-tool"}
            onClick={() => {
              setTool(item.id);
              setDraft(null);
            }}
          >
            {item.label}
          </button>
        ))}
        <span className="draw-separator" />
        <button type="button" className="draw-tool" title="Undo" onClick={undo} disabled={!undoStack.length}>
          ↶
        </button>
        <button type="button" className="draw-tool" title="Redo" onClick={redo} disabled={!redoStack.length}>
          ↷
        </button>
        <button
          type="button"
          className={locked ? "draw-tool active" : "draw-tool"}
          title="Lock drawings"
          onClick={() => setLocked((value) => !value)}
        >
          {locked ? "🔒" : "🔓"}
        </button>
        <button
          type="button"
          className={visible ? "draw-tool active" : "draw-tool"}
          title="Hide/show drawings"
          onClick={() => setVisible((value) => !value)}
        >
          {visible ? "👁" : "🚫"}
        </button>
        <button
          type="button"
          className="draw-tool"
          title="Clear all drawings"
          onClick={() => {
            if (!drawings.length) return;
            if (!window.confirm("Clear all drawings for this instrument and timeframe?")) return;
            setUndoStack((previous) => [...previous, drawings]);
            setRedoStack([]);
            setDrawings([]);
          }}
        >
          🗑
        </button>
        <span className="draw-hint">
          {locked ? "locked" : tool} · auto-saved locally · scroll to zoom · cursor to pan
        </span>
      </div>

      <div className="drawing-canvas-wrap" ref={wrapRef}>
        <canvas
          ref={canvasRef}
          role="img"
          aria-label="Interactive candlestick chart with drawing tools"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={() => {
            setHover(null);
            dragRef.current = null;
          }}
        />
      </div>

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
            <span className="ohlc-value num">{Math.round(last.volume || 0).toLocaleString()}</span>
          </span>
        </div>
      )}
    </div>
  );
}
