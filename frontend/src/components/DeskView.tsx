import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  api,
  type AgentAlert,
  type AssistantAnnotation,
  type AssistantResponse,
  type DeskResponse,
  type NewsResponse,
  type TimeframeKey,
} from "../api/client";
import { useLivePrice } from "../api/useLivePrice";
import { DrawingChart } from "./DrawingChart";

const TIMEFRAMES: TimeframeKey[] = ["1D", "1H", "15M", "5M", "1MIN"];
const TERMINAL_OUTCOMES = new Set([
  "stop_loss_hit",
  "target_2_hit",
  "invalidated",
  "expired",
  "no_trade",
]);

function fmt(value: unknown, digits = 2): string {
  if (value === null || value === undefined) return "n/a";
  if (typeof value === "number") {
    return Number.isFinite(value) ? value.toLocaleString(undefined, { maximumFractionDigits: digits }) : "n/a";
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

function fmtTime(value?: string | null): string {
  if (!value) return "n/a";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function pct(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? `${value.toFixed(2)}%` : "n/a";
}

function NewsTicker({ news }: { news: NewsResponse }) {
  if (!news.items.length) {
    return (
      <div className="news-ticker news-ticker-unavailable">
        <span className="news-tag">NEWS {news.status}</span>
        <span className="news-headline">
          {news.reason ?? "No genuine news source is configured or reachable."}
        </span>
        <span className="news-meta">No headline is generated locally.</span>
      </div>
    );
  }
  const loop = [...news.items, ...news.items];
  return (
    <div className="news-ticker" aria-label="Live market news ticker">
      <div className="news-track">
        {loop.map((item, index) => (
          <a
            key={`${item.id}-${index}`}
            className={`news-item news-${item.sentiment} impact-${item.impact}`}
            href={item.url || undefined}
            target="_blank"
            rel="noreferrer"
          >
            <span className="news-tag">
              {item.market} · {item.sentiment.toUpperCase()}
              {item.impact === "high" ? " · HIGH IMPACT" : ""}
              {item.is_breaking ? " · BREAKING" : ""}
            </span>
            <span className="news-headline">{item.headline}</span>
            <span className="news-meta">
              {item.source} · {fmtTime(item.published_at)}
            </span>
          </a>
        ))}
      </div>
    </div>
  );
}

function LivePriceCard({ desk, ticker }: { desk: DeskResponse; ticker: string }) {
  const live = useLivePrice(ticker);
  const quote = live.quote;
  const freshness = live.stale
    ? "STALE"
    : quote
      ? quote.market_open
        ? "LIVE"
        : "DELAYED"
      : "UNAVAILABLE";
  return (
    <div className="two-price-card price-live">
      <div className="two-price-head">
        <span className="metric-label">Live market price</span>
        <span className={`quality-badge quality-${freshness.toLowerCase()}`}>{freshness}</span>
      </div>
      <strong className="two-price-value num">
        {quote ? quote.ltp.toLocaleString(undefined, { maximumFractionDigits: 2 }) : "Unavailable"}
      </strong>
      <span className="two-price-sub">
        {quote
          ? `${quote.ticker} · ${quote.source} · ${quote.market_open ? "market open" : "market closed"}`
          : live.error ?? "Waiting for the live quote."}
      </span>
      {quote && (
        <>
          <span className={`two-price-change ${(quote.change ?? 0) >= 0 ? "tone-up" : "tone-down"}`}>
            {quote.change !== null ? `${quote.change >= 0 ? "+" : ""}${quote.change.toFixed(2)}` : "n/a"} (
            {quote.change_percent !== null ? `${quote.change_percent.toFixed(2)}%` : "n/a"})
          </span>
          <span className="two-price-meta">
            Provider time: {quote.timestamp_ist} · Connection: {live.connection}
            {live.restFallback ? " · REST fallback" : " · WebSocket"}
          </span>
          <span className="two-price-meta">
            Tick age: {live.tickAgeMs !== null ? `${Math.round(live.tickAgeMs / 1000)}s` : "n/a"} · Delivery:{" "}
            {live.deliveryLatencyMs !== null ? `${live.deliveryLatencyMs}ms` : "n/a"}
          </span>
        </>
      )}
      {!quote && desk.last_candle_price.price !== null && (
        <span className="two-price-meta">
          Last candle close (not a live tick): {fmt(desk.last_candle_price.price)} ·{" "}
          {fmtTime(desk.last_candle_price.timestamp)} · {desk.last_candle_price.provider}
        </span>
      )}
    </div>
  );
}

function AiEntryCard({ desk }: { desk: DeskResponse }) {
  const decision = desk.analysis.decision;
  const levels = decision.levels;
  const setup = decision.setup;
  const plan = desk.agent_plan;
  const planReady = Boolean(plan && plan.status !== "NO_TRADE" && plan.entry != null);
  return (
    <div className="two-price-card price-ai">
      <div className="two-price-head">
        <span className="metric-label">AI suggested entry (not a live price)</span>
        <span className="chip subtle">{plan?.label ?? decision.decision}</span>
      </div>
      {levels ? (
        <>
          <strong className="two-price-value num">
            {fmt(levels.entry)} <span className="two-price-zone">zone {levels.entry_zone.map((v) => fmt(v)).join(" – ")}</span>
          </strong>
          <div className="ai-level-row">
            <span>Stop <b className="num">{fmt(levels.stop_loss)}</b></span>
            <span>T1 <b className="num">{fmt(levels.target_1)}</b></span>
            <span>T2 <b className="num">{fmt(levels.target_2)}</b></span>
            <span>R:R <b className="num">{fmt(levels.risk_reward)}</b></span>
          </div>
          <span className="two-price-meta">
            Strategy: {setup?.setup_type ?? "n/a"} · Valid until: {fmtTime(decision.expires_at)}
          </span>
          <span className="two-price-meta">
            {decision.direction?.toUpperCase()} · Confluence {decision.confluence_score} ·
            Confidence: {decision.confidence_status}
          </span>
          <span className="two-price-waiting-note">Entry is not authorised yet.</span>
        </>
      ) : planReady && plan ? (
        <>
          <strong className="two-price-value num">
            {fmt(plan.entry)}{" "}
            <span className="two-price-zone">
              zone {(plan.entry_zone ?? []).map((v) => fmt(v)).join(" – ")}
            </span>
          </strong>
          <div className="ai-level-row">
            <span>Trigger <b className="num">{fmt(plan.trigger_level)}</b></span>
            <span>Stop <b className="num">{fmt(plan.stop_loss)}</b></span>
            <span>T1 <b className="num">{fmt(plan.target_1)}</b></span>
            <span>T2 <b className="num">{fmt(plan.target_2)}</b></span>
            <span>
              R:R <b className="num">{fmt(plan.risk_reward_t1)} / {fmt(plan.risk_reward_t2)}</b>
            </span>
          </div>
          <span className="two-price-meta">
            {plan.direction?.toUpperCase()} WATCH · basis {plan.bias_source} · size{" "}
            {fmt(plan.position_sizing?.quantity, 0)} · max loss{" "}
            {fmt(plan.position_sizing?.estimated_max_loss)}
          </span>
          <span className="two-price-meta">
            {(plan.distance_to_trigger_pct ?? 0) > 0
              ? `WAITING FOR ENTRY (${fmt(plan.distance_to_trigger_pct)}% to trigger)`
              : "PRICE AT/BEYOND TRIGGER - WAIT FOR RETEST"}
            {" · "}
            {plan.invalidation}
          </span>
          <span className="two-price-waiting-note">{plan.note}</span>
          <details className="ai-plan-details">
            <summary>Why this plan / what is missing</summary>
            <ul className="reason-list">
              {(plan.missing_conditions ?? []).map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ul>
            {plan.confirmation_conditions?.length ? (
              <>
                <span className="metric-label">Confirmation required</span>
                <ul className="reason-list">
                  {plan.confirmation_conditions.map((item, index) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              </>
            ) : null}
          </details>
        </>
      ) : (
        <>
          <strong className="two-price-value two-price-waiting">WAITING FOR ENTRY</strong>
          <span className="two-price-meta">
            No validated entry level. {decision.reasons_against[0] ?? "The decision engine rejected the setup."}
          </span>
        </>
      )}
    </div>
  );
}

function AnalystPanel({ desk }: { desk: DeskResponse }) {
  const forecast = desk.forecast;
  const decision = desk.analysis.decision;
  const validationDecision = desk.validation.decision;
  const regime = desk.validation.regime;
  const news = desk.news;
  const failedGates = decision.gates.filter((gate) => gate.status !== "passed");
  return (
    <section className="panel desk-panel">
      <header className="panel-head">
        <h2>AI market analyst</h2>
        <span className="panel-meta">{desk.timeframe}</span>
      </header>
      <div className="analyst-block">
        <span className="metric-label">Market direction</span>
        <strong>{regime.trend_direction ?? "unavailable"}</strong>
        <span className="validation-note">
          {regime.regime_label ?? regime.regime ?? "Regime unavailable"} · ADX {fmt(regime.adx)} ·
          +DI {fmt(regime.plus_di)} / −DI {fmt(regime.minus_di)}
        </span>
      </div>
      <div className="analyst-block">
        <span className="metric-label">15-minute forecast</span>
        {forecast.status === "ok" ? (
          <>
            <strong className={`tone-${forecast.direction === "bullish" ? "up" : forecast.direction === "bearish" ? "down" : "flat"}`}>
              {forecast.direction} · score {fmt(forecast.score, 0)}
            </strong>
            <span className="validation-note">
              Expected range {fmt(forecast.expected_range?.low)} – {fmt(forecast.expected_range?.high)} ·
              confidence {forecast.confidence_status}
            </span>
            <span className="validation-note">{forecast.invalidation}</span>
          </>
        ) : (
          <strong className="tone-warn">Forecast unavailable: {forecast.reason}</strong>
        )}
      </div>
      <div className="analyst-block">
        <span className="metric-label">Signal</span>
        <strong>{decision.decision}</strong>
        <span className="validation-note">
          Long votes {validationDecision.long_votes.length ? validationDecision.long_votes.join(", ") : "none"} · Short votes{" "}
          {validationDecision.short_votes.length ? validationDecision.short_votes.join(", ") : "none"} · Unverifiable{" "}
          {validationDecision.unverifiable_engines.length ? validationDecision.unverifiable_engines.join(", ") : "none"}
        </span>
        {failedGates.slice(0, 4).map((gate) => (
          <span key={gate.gate} className="validation-note">
            {gate.gate} ({gate.status}): {gate.detail}
          </span>
        ))}
        {decision.reasons_against.slice(0, 4).map((reason, index) => (
          <span key={index} className="validation-note">
            • {reason}
          </span>
        ))}
      </div>
      <div className="analyst-block">
        <span className="metric-label">News impact</span>
        <strong>
          {news.status} · {news.counts?.high_impact ?? 0} high-impact
        </strong>
        <span className="validation-note">
          {news.items.length
            ? `Latest: ${news.items[0]?.headline}`
            : news.reason ?? "No genuine news source is configured."}
        </span>
      </div>
    </section>
  );
}

type HtfPattern = {
  name: string;
  direction: string;
  status: string;
  confirmation_level?: number | null;
  invalidation_level?: number | null;
  formation_start?: string;
  formation_end?: string;
  volume?: { confirmed?: boolean; average_ratio?: number | null; breakout_ratio?: number | null };
  bias_note?: string | null;
};

type HtfAgent = {
  bias?: string;
  weighted_score?: number;
  patterns?: HtfPattern[];
  harmonic_patterns?: Array<{
    name: string;
    direction: string;
    status: string;
    prz: [number, number];
    confirmation_level: number;
    invalidation_level: number;
    ratios: Record<string, number>;
  }>;
  major_zones?: Array<{
    price: number;
    strength: number;
    timeframes: string[];
    kind: string;
    distance_pct: number | null;
  }>;
  pattern_status_counts?: Record<string, number>;
};

type Trap = {
  trap_type: string;
  timestamp?: string;
  price_level: number | null;
  what_happened: string;
  evidence: string[];
  volume_sufficient: boolean;
  reversal_confirmed: boolean;
  invalidation: string;
};

type IntradayTf = {
  key?: string;
  status: string;
  reason?: string;
  structure?: { trend?: string; label?: string };
  vwap?: number | null;
  price_vs_vwap?: string | null;
  indicators?: Record<string, number | null>;
  latest_candle?: {
    observable_facts?: { summary?: string };
    pressure_inference?: { statement?: string };
  };
  candle_patterns?: Array<{ name: string; direction: string; confirmation_status: string }>;
  possible_traps?: Trap[];
  smc?: {
    status?: string;
    summary?: { detected?: string[]; unavailable?: string[] };
    concepts?: Record<string, { status: string; level?: number | null }>;
  };
  volume_trend?: string;
};

type IntradayAgent = {
  bias?: string;
  timeframes?: Record<string, IntradayTf>;
  possible_traps?: Trap[];
};

function HigherTimeframePanel({ desk }: { desk: DeskResponse }) {
  const agent = desk.agents.higher_timeframe as HtfAgent | undefined;
  const patterns = agent?.patterns ?? [];
  const counts = agent?.pattern_status_counts ?? {};
  return (
    <section className="panel desk-panel">
      <header className="panel-head">
        <h2>Big timeframe agent</h2>
        <span className="panel-meta">1Y · 1Mo · 1W · 1D</span>
      </header>
      <div className="metric-grid compact">
        <div className="metric-tile">
          <span className="metric-label">Bias</span>
          <span className="metric-value">{agent?.bias ?? "unavailable"}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Weighted score</span>
          <span className="metric-value num">{fmt(agent?.weighted_score, 0)}</span>
        </div>
        {["FORMING", "CONFIRMED", "FAILED", "INVALIDATED"].map((status) => (
          <div className="metric-tile" key={status}>
            <span className="metric-label">{status}</span>
            <span className="metric-value num">{counts[status] ?? 0}</span>
          </div>
        ))}
      </div>
      {patterns.length ? (
        patterns.slice(0, 8).map((pattern, index) => (
          <div key={`${pattern.name}-${index}`} className="agent-pattern">
            <div className="engine-head">
              <strong>{pattern.name}</strong>
              <span
                className={`chip ${
                  pattern.status === "CONFIRMED"
                    ? "up"
                    : pattern.status === "FAILED" || pattern.status === "INVALIDATED"
                      ? "down"
                      : "warn"
                }`}
              >
                {pattern.status}
              </span>
            </div>
            <p className="validation-note">
              {pattern.direction} · confirmation {fmt(pattern.confirmation_level)} · invalidation{" "}
              {fmt(pattern.invalidation_level)} · volume{" "}
              {pattern.volume?.confirmed ? "confirmed" : "not confirmed"}
            </p>
            <p className="validation-note">
              {fmtTime(pattern.formation_start)} → {fmtTime(pattern.formation_end)}
              {pattern.bias_note ? ` · ${pattern.bias_note}` : ""}
            </p>
          </div>
        ))
      ) : (
        <p className="validation-note">No classic chart pattern detected on the big timeframes.</p>
      )}
      {agent?.harmonic_patterns?.length ? (
        <>
          <h3 className="subhead">Harmonic patterns</h3>
          {agent.harmonic_patterns.map((pattern, index) => (
            <div key={`${pattern.name}-${index}`} className="agent-pattern">
              <div className="engine-head">
                <strong>{pattern.name}</strong>
                <span className={`chip ${pattern.status === "CONFIRMED" ? "up" : pattern.status === "INVALIDATED" ? "down" : "warn"}`}>
                  {pattern.status}
                </span>
              </div>
              <p className="validation-note">
                {pattern.direction} · PRZ {fmt(pattern.prz[0])}–{fmt(pattern.prz[1])} · confirmation{" "}
                {fmt(pattern.confirmation_level)} · invalidation {fmt(pattern.invalidation_level)}
              </p>
              <p className="validation-note">
                {Object.entries(pattern.ratios)
                  .map(([key, value]) => `${key} ${fmt(value, 3)}`)
                  .join(" · ")}
              </p>
            </div>
          ))}
        </>
      ) : null}
      {agent?.major_zones?.length ? (
        <>
          <h3 className="subhead">Major zones</h3>
          <ul className="reason-list">
            {agent.major_zones.slice(0, 6).map((zone, index) => (
              <li key={index}>
                {fmt(zone.price)} · {zone.kind} · strength {zone.strength} ·{" "}
                {zone.timeframes.join(", ")} · {fmt(zone.distance_pct)}% away
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}

function IntradayPanel({ desk }: { desk: DeskResponse }) {
  const agent = desk.agents.intraday as IntradayAgent | undefined;
  const traps: Trap[] = agent?.possible_traps ?? desk.traps;
  return (
    <section className="panel desk-panel">
      <header className="panel-head">
        <h2>Intraday candle agent</h2>
        <span className="panel-meta">15m · 5m · traps</span>
      </header>
      {(["15M", "5M"] as const).map((key) => {
        const tf = agent?.timeframes?.[key];
        return (
          <div key={key} className="agent-tf">
            <div className="engine-head">
              <strong>{key}</strong>
              <span className="chip subtle">{tf?.status ?? "unavailable"}</span>
            </div>
            {tf?.status === "ok" ? (
              <>
                <p className="validation-note">
                  {tf.structure?.label ?? "structure n/a"} · VWAP {fmt(tf.vwap)} (
                  {tf.price_vs_vwap ?? "n/a"}) · volume {tf.volume_trend ?? "n/a"}
                </p>
                <p className="validation-note">
                  EMA20 {fmt(tf.indicators?.ema20)} · EMA50 {fmt(tf.indicators?.ema50)} · RSI14{" "}
                  {fmt(tf.indicators?.rsi14)} · ATR {fmt(tf.indicators?.atr14)} · Vol ratio{" "}
                  {fmt(tf.indicators?.volume_ratio)}
                </p>
                <p className="validation-note">{tf.latest_candle?.observable_facts?.summary}</p>
                <p className="validation-note">
                  <i>{tf.latest_candle?.pressure_inference?.statement}</i>
                </p>
                <p className="validation-note">
                  Recent candle patterns:{" "}
                  {(tf.candle_patterns ?? [])
                    .slice(-3)
                    .map((pattern) => `${pattern.name} (${pattern.confirmation_status})`)
                    .join(", ") || "none"}
                </p>
                {tf.smc?.summary?.detected?.length ? (
                  <p className="validation-note">
                    SMC detected: {tf.smc.summary.detected.slice(0, 10).join(", ")}
                  </p>
                ) : null}
                {tf.smc?.summary?.unavailable?.length ? (
                  <p className="validation-note">
                    SMC unavailable: {tf.smc.summary.unavailable.slice(0, 8).join(", ")}
                  </p>
                ) : null}
              </>
            ) : (
              <p className="validation-note">{tf?.reason ?? "This timeframe is unavailable."}</p>
            )}
          </div>
        );
      })}
      <h3 className="subhead">Possible trader traps</h3>
      {traps.length ? (
        traps.slice(0, 5).map((trap, index) => (
          <div key={index} className="agent-trap">
            <strong>{trap.trap_type.replace(/_/g, " ")}</strong> @ {fmt(trap.price_level)}
            <p className="validation-note">{trap.what_happened}</p>
            <p className="validation-note">
              Volume sufficient: {fmt(trap.volume_sufficient)} · reversal confirmed:{" "}
              {fmt(trap.reversal_confirmed)} · {trap.invalidation}
            </p>
          </div>
        ))
      ) : (
        <p className="validation-note">No possible trap pattern detected.</p>
      )}
    </section>
  );
}

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  facts?: string[];
  unavailable?: string[];
  annotations?: AssistantAnnotation[];
};

function ChatPanel({
  ticker,
  timeframe,
  onAcceptedAnnotations,
}: {
  ticker: string;
  timeframe: TimeframeKey;
  onAcceptedAnnotations: (items: AssistantAnnotation[]) => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [annotationState, setAnnotationState] = useState<Record<string, "accepted" | "hidden">>({});
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [messages]);

  const send = async () => {
    const question = input.trim();
    if (!question || loading) return;
    setInput("");
    setMessages((prev) => [...prev, { id: `${Date.now()}-u`, role: "user", text: question }]);
    setLoading(true);
    try {
      const response: AssistantResponse = await api.chat(ticker, timeframe, question);
      setMessages((prev) => [
        ...prev,
        {
          id: `${Date.now()}-a`,
          role: "assistant",
          text: response.answer,
          facts: response.facts,
          unavailable: response.unavailable,
          annotations: response.annotations,
        },
      ]);
    } catch (err) {
      const message =
        err instanceof ApiError
          ? `${err.detail} (HTTP ${err.status})`
          : err instanceof Error
            ? err.message
            : "Assistant request failed.";
      setMessages((prev) => [...prev, { id: `${Date.now()}-e`, role: "assistant", text: message }]);
    } finally {
      setLoading(false);
    }
  };

  const decide = (key: string, value: "accepted" | "hidden", annotation: AssistantAnnotation) => {
    const next = { ...annotationState, [key]: value };
    setAnnotationState(next);
    const accepted = messages
      .flatMap((message) => message.annotations ?? [])
      .filter((item, index) => next[`${index}-${item.type}-${item.label ?? ""}`] === "accepted");
    onAcceptedAnnotations([...accepted, ...(value === "accepted" ? [annotation] : [])]);
  };

  return (
    <section className="panel desk-panel chat-panel">
      <header className="panel-head">
        <h2>AI chart assistant</h2>
        <span className="panel-meta">Grounded on the selected chart</span>
      </header>
      <div className="chat-list" ref={listRef}>
        {messages.length === 0 && (
          <p className="validation-note">
            Ask about the trend, the 15-minute forecast, a breakout, a possible trap, the AI entry/stop,
            why a signal was generated or rejected, or the news. Answers use only supplied data.
          </p>
        )}
        {messages.map((message) => (
          <div key={message.id} className={`chat-message chat-${message.role}`}>
            <p>{message.text}</p>
            {message.facts?.slice(0, 8).map((fact, index) => (
              <p key={index} className="chat-fact">
                • {fact}
              </p>
            ))}
            {message.unavailable?.length ? (
              <p className="chat-unavailable">Unavailable: {message.unavailable.join(", ")}</p>
            ) : null}
            {message.annotations?.map((annotation, index) => {
              const key = `${index}-${annotation.type}-${annotation.label ?? ""}`;
              const state = annotationState[key];
              return (
                <div key={key} className="chat-annotation">
                  <span>
                    {annotation.type}: {annotation.label ?? ""}{" "}
                    {annotation.price !== undefined ? `@ ${fmt(annotation.price)}` : ""}
                    {annotation.entry !== undefined ? `entry ${fmt(annotation.entry)}` : ""}
                  </span>
                  <span className="chat-annotation-actions">
                    <button type="button" className="btn btn-ghost" onClick={() => decide(key, "accepted", annotation)}>
                      Accept
                    </button>
                    <button type="button" className="btn btn-ghost" onClick={() => decide(key, "hidden", annotation)}>
                      {state === "accepted" ? "Remove" : "Hide"}
                    </button>
                  </span>
                </div>
              );
            })}
          </div>
        ))}
        {loading && <p className="validation-note">Analysing the selected chart…</p>}
      </div>
      <div className="chat-input-row">
        <input
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void send();
          }}
          placeholder="Ask about this chart…"
          aria-label="Ask the AI chart assistant"
        />
        <button type="button" className="btn btn-primary" onClick={() => void send()} disabled={loading || !input.trim()}>
          Send
        </button>
      </div>
    </section>
  );
}

function AlertsPanel({
  desk,
  onOutcome,
}: {
  desk: DeskResponse;
  onOutcome: (alert: AgentAlert, outcome: string) => void;
}) {
  const items = desk.alerts_persisted?.items ?? [];
  const execution = desk.agents.execution as { bias?: string } | undefined;
  return (
    <section className="panel desk-panel">
      <header className="panel-head">
        <h2>1m action alerts</h2>
        <span className="panel-meta">
          {execution?.bias ? `1m bias ${execution.bias} · ` : ""}
          {desk.alerts_persisted
            ? `${desk.alerts_persisted.created} new · ${desk.alerts_persisted.unchanged} deduplicated`
            : "not persisted"}
        </span>
      </header>
      {items.length === 0 ? (
        <p className="validation-note">No alerts recorded yet.</p>
      ) : (
        <div className="alert-list">
          {items.slice(0, 12).map((alert) => (
            <div key={alert.id} className={`alert-row alert-${alert.severity}`}>
              <div>
                <strong>{alert.alert_type}</strong>
                <span className="panel-meta">
                  {" "}
                  · {alert.ticker} {alert.timeframe} · {fmtTime(alert.created_at)}
                </span>
                <p>{alert.reason}</p>
                <span className="validation-note">
                  Entry {fmt(alert.entry)} · Stop {fmt(alert.stop_loss)} · T1 {fmt(alert.target_1)} · T2{" "}
                  {fmt(alert.target_2)} · Status {alert.status} · Outcome {alert.outcome ?? "pending"}
                </span>
              </div>
              {!TERMINAL_OUTCOMES.has(alert.outcome ?? "") && (
                <div className="alert-actions">
                  {["entry_triggered", "target_1_hit", "target_2_hit", "stop_loss_hit", "invalidated"].map(
                    (outcome) => (
                      <button
                        key={outcome}
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => onOutcome(alert, outcome)}
                      >
                        {outcome.replace(/_/g, " ")}
                      </button>
                    )
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function PaperStrip({ desk }: { desk: DeskResponse }) {
  const paper = desk.paper;
  const metrics = desk.validation.backtest.metrics ?? {};
  return (
    <section className="panel desk-panel">
      <header className="panel-head">
        <h2>Paper trading & strategy performance</h2>
        <span className="panel-meta">Simulation only</span>
      </header>
      <div className="metric-grid">
        <div className="metric-tile">
          <span className="metric-label">Equity</span>
          <span className="metric-value num">{fmt(paper?.account.equity)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Cash</span>
          <span className="metric-value num">{fmt(paper?.account.cash)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Open positions</span>
          <span className="metric-value num">{fmt(paper?.account.open_positions, 0)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Daily loss %</span>
          <span className="metric-value num">{pct(paper?.account.daily_loss_pct)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Drawdown %</span>
          <span className="metric-value num">{pct(paper?.account.drawdown_pct)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Win rate</span>
          <span className="metric-value num">{fmt(paper?.performance.win_rate)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Expectancy</span>
          <span className="metric-value num">{fmt(paper?.performance.expectancy)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Total PnL</span>
          <span className="metric-value num">{fmt(paper?.performance.total_pnl)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Backtest trades</span>
          <span className="metric-value num">{fmt(metrics.trades, 0)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Backtest expectancy (R)</span>
          <span className="metric-value num">{fmt(metrics.expectancy_r)}</span>
        </div>
        <div className="metric-tile">
          <span className="metric-label">Backtest max DD %</span>
          <span className="metric-value num">{fmt(metrics.max_drawdown_pct)}</span>
        </div>
      </div>
      <p className="validation-note">
        Risk per trade {desk.risk.risk_per_trade_pct}% · Max concurrent risk{" "}
        {desk.risk.max_concurrent_risk_pct}% · Live order execution:{" "}
        {desk.risk.live_order_execution ? "enabled" : "disabled"}
      </p>
    </section>
  );
}

export function DeskView({ ticker }: { ticker: string }) {
  const [timeframe, setTimeframe] = useState<TimeframeKey>("5M");
  const [desk, setDesk] = useState<DeskResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [acceptedAnnotations, setAcceptedAnnotations] = useState<AssistantAnnotation[]>([]);
  const [notificationState, setNotificationState] = useState<string>(
    typeof Notification === "undefined" ? "unsupported" : Notification.permission
  );
  const seenAlerts = useRef<Set<number>>(new Set());

  const load = () => {
    setLoading(true);
    setError(null);
    api
      .getDesk(ticker, timeframe)
      .then((result) => setDesk(result))
      .catch((err) => {
        setDesk(null);
        setError(
          err instanceof ApiError
            ? `${err.detail} (HTTP ${err.status})`
            : err instanceof Error
              ? err.message
              : "AI desk request failed."
        );
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker, timeframe]);

  useEffect(() => {
    const items = desk?.alerts_persisted?.items ?? [];
    const fresh = items.filter((item) => !seenAlerts.current.has(item.id));
    items.forEach((item) => seenAlerts.current.add(item.id));
    if (
      fresh.length > 0 &&
      typeof Notification !== "undefined" &&
      Notification.permission === "granted"
    ) {
      fresh.slice(0, 3).forEach((item) => {
        new Notification(`${item.alert_type} · ${item.ticker}`, { body: item.reason });
      });
    }
  }, [desk?.alerts_persisted]);

  const markers = useMemo(
    () =>
      (desk?.candles.patterns ?? []).slice(-12).map((pattern) => ({
        index: pattern.index,
        label: pattern.name,
        direction: pattern.direction,
        status: pattern.confirmation_status,
      })),
    [desk?.candles.patterns]
  );

  const acceptedLevels = acceptedAnnotations
    .filter((item) => item.type === "horizontal" && item.price !== undefined)
    .map((item) => item.price as number);
  const acceptedTrade = acceptedAnnotations.find((item) => item.type === "trade");
  const levels = useMemo(
    () => [...((desk?.candles.levels.levels ?? []).map((level) => level.price)), ...acceptedLevels],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [desk?.candles.levels.levels, acceptedAnnotations]
  );
  const overlay = useMemo(
    () => ({
      entry: acceptedTrade?.entry ?? desk?.analysis.decision.levels?.entry ?? null,
      stop: acceptedTrade?.stop ?? desk?.analysis.decision.levels?.stop_loss ?? null,
      target1: acceptedTrade?.target_1 ?? desk?.analysis.decision.levels?.target_1 ?? null,
      target2: acceptedTrade?.target_2 ?? desk?.analysis.decision.levels?.target_2 ?? null,
    }),
    [acceptedTrade, desk?.analysis.decision.levels]
  );

  const requestNotifications = async () => {
    if (typeof Notification === "undefined") return;
    const permission = await Notification.requestPermission();
    setNotificationState(permission);
  };

  const handleOutcome = async (alert: AgentAlert, outcome: string) => {
    try {
      await api.recordAlertOutcome(alert.id, outcome, alert.price ?? undefined);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record the alert outcome.");
    }
  };

  const qualityStatus = desk?.data_quality.status;

  return (
    <div className="desk-view">
      <NewsTicker news={desk?.news ?? { status: "UNAVAILABLE", items: [] }} />

      <div className="desk-toolbar">
        <div className="segmented">
          {TIMEFRAMES.map((key) => (
            <button
              key={key}
              type="button"
              className={key === timeframe ? "segmented-btn active" : "segmented-btn"}
              onClick={() => setTimeframe(key)}
            >
              {key === "1MIN" ? "1m" : key}
            </button>
          ))}
        </div>
        {qualityStatus && (
          <span className={`quality-badge quality-${qualityStatus.toLowerCase()}`}>{qualityStatus}</span>
        )}
        <span className="chip subtle">{desk?.market?.session ?? "session unavailable"}</span>
        <button type="button" className="btn btn-ghost" onClick={requestNotifications}>
          Notifications: {notificationState}
        </button>
        <button type="button" className="btn btn-ghost" onClick={load} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {error && (
        <div className="error-strip" role="alert">
          <span>{error}</span>
        </div>
      )}

      {desk && (
        <>
          <div className="two-price-grid">
            <LivePriceCard desk={desk} ticker={ticker} />
            <AiEntryCard desk={desk} />
          </div>

          <div className="desk-grid">
            <div className="desk-main">
              <section className="panel desk-panel">
                <header className="panel-head">
                  <h2>
                    {desk.ticker} · {desk.timeframe}
                  </h2>
                  <span className="panel-meta">
                    {desk.last_candle_price.provider} · {fmtTime(desk.last_candle_price.timestamp)}
                  </span>
                </header>
                <DrawingChart
                  candles={desk.candles.candles}
                  levels={levels}
                  markers={markers}
                  overlay={overlay}
                  drawingsKey={`${desk.ticker}:${desk.timeframe}`}
                  height={400}
                  emptyLabel="No genuine candles are available for this timeframe."
                />
              </section>
              <div className="agent-layer-grid">
                <HigherTimeframePanel desk={desk} />
                <IntradayPanel desk={desk} />
              </div>
              <ChatPanel
                ticker={ticker}
                timeframe={timeframe}
                onAcceptedAnnotations={setAcceptedAnnotations}
              />
            </div>
            <aside className="desk-side">
              <AnalystPanel desk={desk} />
              <section className="panel desk-panel">
                <header className="panel-head">
                  <h2>Confluence</h2>
                  <span className="panel-meta">1m cannot override</span>
                </header>
                <p className="validation-note">{desk.agents.confluence?.summary ?? "Confluence unavailable."}</p>
                <p className="validation-note">
                  Alignment: {desk.agents.confluence?.alignment ?? "unknown"} · Final state:{" "}
                  {desk.agents.confluence?.final_state ?? "unknown"}
                </p>
                {desk.traps.length > 0 && (
                  <>
                    <h3 className="subhead">Possible traps</h3>
                    {desk.traps.slice(0, 5).map((trap, index) => (
                      <p key={index} className="validation-note">
                        {trap.trap_type} @ {fmt(trap.price_level)} · volume sufficient:{" "}
                        {fmt(trap.volume_sufficient)} · reversal confirmed: {fmt(trap.reversal_confirmed)}
                      </p>
                    ))}
                  </>
                )}
              </section>
            </aside>
          </div>

          <div className="desk-bottom">
            <AlertsPanel desk={desk} onOutcome={handleOutcome} />
            <PaperStrip desk={desk} />
          </div>
        </>
      )}
    </div>
  );
}
