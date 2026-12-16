import { useId } from "react";

type Tone = "up" | "down" | "flat" | "accent";

type Props = {
  values: number[];
  tone?: Tone;
  width?: number;
  height?: number;
  strokeWidth?: number;
  filled?: boolean;
  className?: string;
};

function buildPath(values: number[], width: number, height: number, pad: number) {
  if (values.length === 0) return null;

  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || Math.abs(max) || 1;
  const usableW = width - pad * 2;
  const usableH = height - pad * 2;
  const step = values.length > 1 ? usableW / (values.length - 1) : 0;

  const points = values.map((value, index) => {
    const x = pad + index * step;
    const y = pad + usableH - ((value - min) / span) * usableH;
    return { x, y };
  });

  const line = points
    .map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)} ${point.y.toFixed(2)}`)
    .join(" ");

  const area = `${line} L${(pad + usableW).toFixed(2)} ${height - pad} L${pad} ${
    height - pad
  } Z`;

  return { line, area, last: points[points.length - 1] };
}

export function Sparkline({
  values,
  tone = "accent",
  width = 96,
  height = 32,
  strokeWidth = 1.9,
  filled = true,
  className = "",
}: Props) {
  const gradientId = useId().replace(/:/g, "");
  const clean = values.filter((value) => Number.isFinite(value));

  if (clean.length < 2) {
    return <span className={`sparkline sparkline-empty ${className}`} aria-hidden="true" />;
  }

  const geometry = buildPath(clean, width, height, 2.5);
  if (!geometry) return null;

  return (
    <svg
      className={`sparkline tone-${tone} ${className}`}
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      role="img"
      aria-label="Intraday price trend"
      preserveAspectRatio="none"
    >
      {filled && (
        <>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="currentColor" stopOpacity="0.28" />
              <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={geometry.area} fill={`url(#${gradientId})`} stroke="none" />
        </>
      )}
      <path
        d={geometry.line}
        fill="none"
        stroke="currentColor"
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
      <circle cx={geometry.last.x} cy={geometry.last.y} r="2" fill="currentColor" />
    </svg>
  );
}
