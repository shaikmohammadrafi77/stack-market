import { useEffect, useRef, useState } from "react";
import { ApiError, api, type LivePriceResponse } from "./client";

const POLL_INTERVAL_MS = 5000;
const WS_RETRY_MS = 3000;
const STALE_AFTER_MS = 10_000;

const API_BASE = (import.meta as any).env?.VITE_API_BASE_URL || "http://localhost:8000";
const WS_URL = `${String(API_BASE).replace(/^http/, "ws")}/api/ws/live`;

export type LiveConnectionState = "connecting" | "open" | "closed" | "error";

export type LivePriceState = {
  /** Last successfully fetched quote for the active ticker (kept on errors). */
  quote: LivePriceResponse | null;
  /** Human-readable error for the current ticker, or null while healthy. */
  error: string | null;
  /** True when the error is an Upstox authentication problem (HTTP 401). */
  authError: boolean;
  /** True until the first request for the active ticker settles. */
  loading: boolean;
  /** Local timestamp (ms) of the last successful quote. */
  lastUpdatedAt: number | null;
  /** WebSocket connection state. */
  connection: LiveConnectionState;
  /** Upstream reconnect count reported by the backend. */
  reconnectCount: number;
  /** Age of the latest tick in milliseconds (exchange time to now). */
  tickAgeMs: number | null;
  /** Local receipt time minus exchange trade time; negative means the local clock is behind. */
  clockSkewMs: number | null;
  /** Client receive time minus backend send time (clock-dependent). */
  deliveryLatencyMs: number | null;
  /** True when the last quote is older than the staleness threshold. */
  stale: boolean;
  /** Where the displayed quote came from. */
  source: string | null;
  /** True while the REST endpoint is the active fallback. */
  restFallback: boolean;
};

type Tick = {
  ticker: string;
  last_price: number;
  previous_close: number | null;
  last_traded_time?: string | null;
  last_traded_time_ms?: number | null;
  received_at: string;
  received_at_ms: number;
  tick_age_ms?: number | null;
  clock_skew_ms?: number | null;
  source: string;
};

type StreamEnvelope = {
  type?: string;
  tick?: Tick;
  ticks?: Tick[];
  market_open?: boolean;
  server_sent_at_ms?: number;
  reconnect_count?: number;
  subscribed_tickers?: string[];
  connected?: boolean;
  detail?: string;
  error?: string;
};

const EMPTY_STATE: LivePriceState = {
  quote: null,
  error: null,
  authError: false,
  loading: false,
  lastUpdatedAt: null,
  connection: "connecting",
  reconnectCount: 0,
  tickAgeMs: null,
  clockSkewMs: null,
  deliveryLatencyMs: null,
  stale: false,
  source: null,
  restFallback: false,
};

function describeError(err: unknown): { error: string; authError: boolean } {
  if (err instanceof ApiError) {
    const message = err.detail?.trim() || `Live price request failed (${err.status}).`;
    return { error: message, authError: err.status === 401 };
  }
  const message =
    err instanceof Error && err.message
      ? err.message
      : "Live price is unavailable right now.";
  return { error: message, authError: false };
}

/** ISO string carrying the IST offset, so Date parsing stays unambiguous. */
function istIso(ms: number): string {
  return new Date(ms + 5.5 * 60 * 60 * 1000).toISOString().replace("Z", "+05:30");
}

function quoteFromTick(tick: Tick, marketOpen: boolean): LivePriceResponse | null {
  const ltp = Number(tick.last_price);
  if (!Number.isFinite(ltp) || ltp <= 0) return null;
  const previous = tick.previous_close;
  const change =
    previous != null && Number.isFinite(previous) && previous > 0 ? ltp - previous : null;
  const changePercent = change != null && previous ? (change / previous) * 100 : null;
  return {
    ticker: tick.ticker,
    ltp,
    previous_close: previous,
    change,
    change_percent: changePercent,
    timestamp_utc: tick.received_at,
    timestamp_ist: istIso(tick.received_at_ms),
    source: tick.source || "upstox_websocket",
    market_open: marketOpen,
    currency: "INR",
  };
}

/**
 * Streams Upstox live quotes over the backend WebSocket and falls back to the
 * REST endpoint (`GET /api/live/{ticker}`) when the stream is unavailable,
 * disconnected, or not subscribed to the active ticker.
 *
 * - One backend-owned upstream connection is shared by every browser tab.
 * - REST polling never overlaps: the next poll is scheduled after settlement.
 * - Polling and tick-age updates pause while the tab is hidden.
 * - The last good quote is preserved on transient errors and flagged stale.
 */
export function useLivePrice(
  ticker: string | null | undefined,
  { enabled = true, intervalMs = POLL_INTERVAL_MS }: { enabled?: boolean; intervalMs?: number } = {}
): LivePriceState {
  const [state, setState] = useState<LivePriceState>(EMPTY_STATE);
  const pendingRef = useRef<{ quote: LivePriceResponse; tickAgeMs: number | null; deliveryLatencyMs: number | null; clockSkewMs: number | null } | null>(null);
  const metaRef = useRef<{ tickAgeMs: number | null; at: number }>({ tickAgeMs: null, at: 0 });
  const active = Boolean(enabled && ticker && ticker.trim());

  useEffect(() => {
    const symbol = (ticker ?? "").trim().toUpperCase();
    if (!enabled || !symbol) {
      setState(EMPTY_STATE);
      return;
    }

    let cancelled = false;
    let pollTimer: number | null = null;
    let retryTimer: number | null = null;
    let ageTimer: number | null = null;
    let inFlight = false;
    let socket: WebSocket | null = null;
    let socketOpen = false;
    let supported: string[] | null = null;

    setState({ ...EMPTY_STATE, loading: true });

    const clearPoll = () => {
      if (pollTimer != null) {
        window.clearTimeout(pollTimer);
        pollTimer = null;
      }
    };

    const streamCoversTicker = () => socketOpen && (supported == null || supported.includes(symbol));

    const rememberMeta = (tickAgeMs: number | null, deliveryLatencyMs: number | null) => {
      metaRef.current = { tickAgeMs, at: Date.now() };
      return deliveryLatencyMs;
    };

    const applyQuote = (
      quote: LivePriceResponse,
      tickAgeMs: number | null,
      deliveryLatencyMs: number | null,
      clockSkewMs: number | null = null
    ) => {
      if (cancelled) return;
      const latency = rememberMeta(tickAgeMs, deliveryLatencyMs);
      setState((prev) => ({
        ...prev,
        quote,
        error: null,
        authError: false,
        loading: false,
        lastUpdatedAt: Date.now(),
        tickAgeMs,
        clockSkewMs,
        deliveryLatencyMs: latency,
        stale: false,
        source: quote.source,
      }));
    };

    const handleTick = (tick: Tick, marketOpen: boolean, sentAtMs?: number) => {
      if (tick.ticker !== symbol) return;
      const quote = quoteFromTick(tick, marketOpen);
      if (!quote) return;
      const tickAge = tick.tick_age_ms ?? null;
      const delivery = sentAtMs != null ? Date.now() - sentAtMs : null;
      const skew = tick.clock_skew_ms ?? null;
      if (document.visibilityState === "hidden") {
        pendingRef.current = { quote, tickAgeMs: tickAge, deliveryLatencyMs: delivery, clockSkewMs: skew };
        return;
      }
      applyQuote(quote, tickAge, delivery, skew);
    };

    const schedulePoll = (delay = intervalMs) => {
      clearPoll();
      if (cancelled || document.visibilityState === "hidden") return;
      pollTimer = window.setTimeout(() => {
        void poll();
      }, delay);
    };

    const poll = async () => {
      if (cancelled || inFlight) return;
      if (document.visibilityState === "hidden") return;

      if (streamCoversTicker()) {
        setState((prev) => (prev.restFallback ? { ...prev, restFallback: false } : prev));
        schedulePoll();
        return;
      }

      inFlight = true;
      try {
        const next = await api.getLivePrice(symbol);
        if (cancelled) return;
        if (!Number.isFinite(next.ltp) || next.ltp <= 0) {
          setState((prev) => ({
            ...prev,
            loading: false,
            authError: false,
            error: "Live price returned an invalid value.",
          }));
          return;
        }
        applyQuote(next, null, null);
        setState((prev) => ({ ...prev, restFallback: true }));
      } catch (err) {
        if (cancelled) return;
        const { error, authError } = describeError(err);
        setState((prev) => ({ ...prev, loading: false, error, authError, restFallback: true }));
      } finally {
        inFlight = false;
        schedulePoll();
      }
    };

    const scheduleWsRetry = () => {
      if (retryTimer != null) window.clearTimeout(retryTimer);
      retryTimer = window.setTimeout(connect, WS_RETRY_MS);
    };

    const connect = () => {
      if (cancelled) return;
      setState((prev) => ({ ...prev, connection: prev.connection === "open" ? prev.connection : "connecting" }));
      let next: WebSocket;
      try {
        next = new WebSocket(WS_URL);
      } catch {
        setState((prev) => ({ ...prev, connection: "error" }));
        scheduleWsRetry();
        return;
      }
      socket = next;

      next.onopen = () => {
        if (cancelled) {
          next.close();
          return;
        }
        socketOpen = true;
        setState((prev) => ({ ...prev, connection: "open" }));
      };

      next.onmessage = (event: MessageEvent<string>) => {
        if (cancelled) return;
        let payload: StreamEnvelope;
        try {
          payload = JSON.parse(event.data) as StreamEnvelope;
        } catch {
          return;
        }
        if (payload.type === "status") {
          if (Array.isArray(payload.subscribed_tickers)) supported = payload.subscribed_tickers;
          setState((prev) => ({
            ...prev,
            connection: payload.connected ? "open" : prev.connection,
            reconnectCount: Number(payload.reconnect_count ?? prev.reconnectCount),
          }));
          return;
        }
        if (payload.type === "tick" && payload.tick) {
          handleTick(payload.tick, Boolean(payload.market_open), payload.server_sent_at_ms);
          return;
        }
        if (payload.type === "snapshot" && Array.isArray(payload.ticks)) {
          for (const tick of payload.ticks) {
            handleTick(tick, Boolean(payload.market_open), payload.server_sent_at_ms);
          }
          return;
        }
        if (payload.type === "error") {
          setState((prev) => ({
            ...prev,
            error: String(payload.detail ?? payload.error ?? "Live stream unavailable."),
          }));
        }
      };

      next.onerror = () => {
        if (cancelled) return;
        setState((prev) => ({ ...prev, connection: "error" }));
      };

      next.onclose = () => {
        socketOpen = false;
        if (socket === next) socket = null;
        if (cancelled) return;
        setState((prev) => ({ ...prev, connection: "closed", restFallback: true }));
        scheduleWsRetry();
        void poll();
      };
    };

    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        const pending = pendingRef.current;
        pendingRef.current = null;
        if (pending) applyQuote(pending.quote, pending.tickAgeMs, pending.deliveryLatencyMs, pending.clockSkewMs);
        void poll();
      } else {
        clearPoll();
      }
    };

    ageTimer = window.setInterval(() => {
      if (cancelled || document.visibilityState === "hidden") return;
      setState((prev) => {
        if (prev.lastUpdatedAt == null) return prev;
        const elapsed = Date.now() - metaRef.current.at;
        const tickAgeMs = metaRef.current.tickAgeMs != null ? metaRef.current.tickAgeMs + elapsed : null;
        const stale = Date.now() - prev.lastUpdatedAt > STALE_AFTER_MS;
        if (tickAgeMs === prev.tickAgeMs && stale === prev.stale) return prev;
        return { ...prev, tickAgeMs, stale };
      });
    }, 1000);

    document.addEventListener("visibilitychange", onVisibilityChange);
    connect();
    void poll();

    return () => {
      cancelled = true;
      clearPoll();
      if (retryTimer != null) window.clearTimeout(retryTimer);
      if (ageTimer != null) window.clearInterval(ageTimer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
      socket = null;
      pendingRef.current = null;
    };
  }, [ticker, enabled, intervalMs]);

  return active ? state : EMPTY_STATE;
}
