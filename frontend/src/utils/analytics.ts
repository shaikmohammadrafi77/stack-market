import type { PredictionResponse } from "../api/client";

export type Direction = "up" | "down" | "flat";

/** A small neutral band keeps near-flat moves from reading as bullish/bearish. */
export function directionFromPct(value?: number | null, neutralBand = 0.05): Direction {
  if (value == null || !Number.isFinite(value)) return "flat";
  if (value > neutralBand) return "up";
  if (value < -neutralBand) return "down";
  return "flat";
}

export function directionLabel(direction: Direction): "Bullish" | "Bearish" | "Neutral" {
  if (direction === "up") return "Bullish";
  if (direction === "down") return "Bearish";
  return "Neutral";
}

export function stdev(values: number[]): number | null {
  if (values.length < 2) return null;
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const variance =
    values.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (values.length - 1);
  return Math.sqrt(variance);
}

/**
 * Estimate the typical 1-hour move from the realised volatility of the
 * returned 5-minute bars (stdev of bar returns scaled by sqrt(bars)).
 * Purely derived from API data — no synthetic values.
 */
export function realizedHorizonMovePct(
  prediction: PredictionResponse | null,
  horizonMinutes = 60,
  barMinutes = 5
): number | null {
  const closes = (prediction?.recent_prices ?? [])
    .map((point) => point.close)
    .filter((value) => Number.isFinite(value));

  if (closes.length < 3) return null;

  const returns: number[] = [];
  for (let i = 1; i < closes.length; i += 1) {
    const previous = closes[i - 1];
    if (previous !== 0) returns.push((closes[i] - previous) / previous);
  }

  const sd = stdev(returns);
  if (sd == null) return null;

  const bars = Math.max(1, Math.round(horizonMinutes / barMinutes));
  return sd * Math.sqrt(bars) * 100;
}

export type RiskLevel = {
  level: "Low" | "Moderate" | "High";
  tone: "up" | "warn" | "down";
};

export function riskFromMovePct(movePct: number | null): RiskLevel | null {
  if (movePct == null || !Number.isFinite(movePct)) return null;
  if (movePct < 0.35) return { level: "Low", tone: "up" };
  if (movePct < 0.9) return { level: "Moderate", tone: "warn" };
  return { level: "High", tone: "down" };
}
