import type { DecisionGate, TradingDecision } from "../api/client";

export type Tone = "up" | "down" | "warn" | "flat";

export function decisionTone(decision: string | null | undefined): Tone {
  switch (decision) {
    case "BUY":
      return "up";
    case "SELL":
      return "down";
    case "WAIT":
      return "warn";
    default:
      return "flat";
  }
}

export function regimeTone(regime: string | null | undefined): Tone {
  if (!regime) return "flat";
  if (regime.includes("strong_bullish") || regime === "weak_bullish") return "up";
  if (regime.includes("strong_bearish") || regime === "weak_bearish") return "down";
  return "warn";
}

export function regimeLabel(regime: string | null | undefined): string {
  if (!regime) return "—";
  return regime.replace(/_/g, " ");
}

export function gateTone(status: DecisionGate["status"] | string): Tone {
  if (status === "passed") return "up";
  if (status === "failed") return "down";
  return "warn";
}

export function scoreTone(score: number | null | undefined): Tone {
  if (score == null) return "flat";
  if (score >= 20) return "up";
  if (score <= -20) return "down";
  return "warn";
}

export function relativeTone(label: string | null | undefined): Tone {
  if (label === "outperforming") return "up";
  if (label === "underperforming") return "down";
  return "flat";
}

export function statusTone(status: string | null | undefined): Tone {
  if (!status) return "flat";
  if (status === "ok" || status === "confirmed" || status === "passed" || status === "LIVE") return "up";
  if (
    status === "missing" ||
    status === "failed" ||
    status === "insufficient" ||
    status === "UNAVAILABLE"
  )
    return "down";
  if (
    status === "stale" ||
    status === "provisional" ||
    status === "waived" ||
    status === "STALE" ||
    status === "DELAYED" ||
    status === "INCOMPLETE"
  )
    return "warn";
  return "flat";
}

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatInteger(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(value);
}

export function formatDateIst(iso: string | null | undefined, withTime = true): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "—";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit", hour12: false } : {}),
  }).format(new Date(ms));
}

export function decisionSummary(decision: TradingDecision | null | undefined): string {
  if (!decision) return "No decision yet.";
  if (decision.decision === "BUY" || decision.decision === "SELL") {
    return `${decision.decision} ${decision.ticker} with ${decision.confluence_score}/100 confluence.`;
  }
  if (decision.decision === "WAIT") {
    return decision.wait_trigger || "Wait for confirmation before acting.";
  }
  return decision.reasons_against[0] || "No actionable signal.";
}

export function expiryState(iso: string | null | undefined): { expired: boolean; label: string } {
  if (!iso) return { expired: false, label: "—" };
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return { expired: false, label: "—" };
  const expired = ms < Date.now();
  return { expired, label: `${formatDateIst(iso)}${expired ? " (expired)" : ""}` };
}

export const DECISION_TONE_CLASS: Record<Tone, string> = {
  up: "tone-up",
  down: "tone-down",
  warn: "tone-warn",
  flat: "tone-flat",
};
