import type { PredictionResponse } from "../api/client";

export type QuoteInfo = {
  last: number;
  change: number | null;
  changePct: number | null;
  currency?: string | null;
  spark: number[];
  volume: number | null;
  updatedAt: string;
};

/**
 * Derive a lightweight quote for watchlist/index rows from the prediction
 * response we already fetch. The percentage is the price change across the
 * returned intraday window (the API does not expose a dedicated quote endpoint).
 */
export function quoteFromPrediction(prediction: PredictionResponse): QuoteInfo {
  const points = prediction.recent_prices ?? [];
  const closes = points.map((point) => point.close).filter((value) => Number.isFinite(value));

  const first = closes[0];
  const lastBar = closes[closes.length - 1];
  const last = Number.isFinite(prediction.last_close) ? prediction.last_close : lastBar;
  const hasWindow = Number.isFinite(first) && Number.isFinite(lastBar) && first !== 0;

  const volumes = points
    .map((point) => point.volume)
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value));

  return {
    last,
    change: hasWindow ? lastBar - first : null,
    changePct: hasWindow ? ((lastBar - first) / first) * 100 : null,
    currency: prediction.currency ?? null,
    spark: closes,
    volume: volumes.length > 0 ? volumes.reduce((sum, value) => sum + value, 0) : null,
    updatedAt: prediction.generated_at,
  };
}

export type MarketBreadth = {
  total: number;
  advancing: number;
  declining: number;
  unchanged: number;
  advancingPct: number | null;
};

export function marketBreadth(quotes: Record<string, QuoteInfo>): MarketBreadth {
  const values = Object.values(quotes)
    .map((quote) => quote.changePct)
    .filter((value): value is number => value != null && Number.isFinite(value));

  const advancing = values.filter((value) => value > 0.001).length;
  const declining = values.filter((value) => value < -0.001).length;

  return {
    total: values.length,
    advancing,
    declining,
    unchanged: values.length - advancing - declining,
    advancingPct: values.length > 0 ? (advancing / values.length) * 100 : null,
  };
}

export function aggregateVolume(quotes: Record<string, QuoteInfo>): number | null {
  const volumes = Object.values(quotes)
    .map((quote) => quote.volume)
    .filter((value): value is number => value != null && Number.isFinite(value));

  return volumes.length > 0 ? volumes.reduce((sum, value) => sum + value, 0) : null;
}

/** One data point per symbol, used for a compact volume-distribution sparkline. */
export function volumeSeries(quotes: Record<string, QuoteInfo>): number[] {
  return Object.values(quotes)
    .map((quote) => quote.volume)
    .filter((value): value is number => value != null && Number.isFinite(value));
}
