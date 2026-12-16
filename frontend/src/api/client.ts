export type PredictionPoint = {
  timestamp: string;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  close: number;
  volume?: number | null;
};

export type PredictionResponse = {
  ticker: string;
  horizon_minutes: number;
  generated_at: string;
  last_close: number;
  predicted_close: number;
  predicted_change_pct: number;
  currency?: string | null;
  model_name: string;
  model_source: string;
  data_source: string;
  data_source_note?: string | null;
  validated: boolean;
  disclaimer: string;
  recent_prices: PredictionPoint[];
};

export type HealthResponse = {
  status: string;
  env: string;
  time_utc: string;
  database_configured: boolean;
  s3_bucket: string;
  s3_model_enabled: boolean;
};

export type ModelMetricsResponse = {
  available: boolean;
  source_path: string;
  metrics?: {
    model_name?: string;
    baseline_name?: string;
    rows_trainable?: number;
    walk_forward_splits?: number;
    average?: {
      mae?: number;
      rmse?: number;
      mape?: number;
      directional_accuracy?: number;
      baseline_mae?: number;
      baseline_rmse?: number;
      baseline_mape?: number;
      beats_baseline_mae?: boolean;
      beats_baseline_rmse?: boolean;
      beats_baseline_mape?: boolean;
    };
    data_window?: {
      start_utc?: string;
      end_utc?: string;
      source?: string;
    };
    [key: string]: unknown;
  } | null;
  message?: string | null;
};

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

const API_BASE = (import.meta as any).env?.VITE_API_BASE_URL || "http://localhost:8000";
const REQUEST_TIMEOUT_MS = 25000;

async function request<T>(path: string): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE}${path}`, { signal: controller.signal });
    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        if (typeof body?.detail === "string" && body.detail.trim()) {
          detail = body.detail; // use API detail text (e.g. 503 dev-only message)
        }
      } catch {
        // ignore JSON parse errors; keep fallback
      }
      throw new ApiError(res.status, detail);
    }
    return (await res.json()) as T;
  } catch (err: any) {
    if (err?.name === "AbortError") {
      throw new Error("Request timed out while waiting for prediction.");
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
}

export const api = {
  getHealth: () => request<HealthResponse>("/api/health"),
  getPrediction: (ticker: string) =>
    request<PredictionResponse>(`/api/predict?ticker=${encodeURIComponent(ticker)}`),
  getModelMetrics: () => request<ModelMetricsResponse>("/api/model-metrics"),
};
