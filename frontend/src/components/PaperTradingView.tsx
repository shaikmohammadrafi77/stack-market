import { useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type PaperAccountResponse,
  type PaperTrade,
  type TradingSetup,
} from "../api/client";
import { formatPct } from "../utils/format";
import {
  formatDateIst,
  formatInteger,
  formatNumber,
} from "../utils/trading";
import { Icon } from "./icons";

export type PaperDraft = {
  ticker: string;
  setup: TradingSetup;
  confluence: number;
};

type Props = {
  draft: PaperDraft | null;
  onDraftConsumed: () => void;
  currentPrice: number | null;
  onChanged: () => void;
};

type FormState = {
  ticker: string;
  side: "BUY" | "SELL";
  entry: string;
  stop: string;
  target1: string;
  target2: string;
  quantity: string;
  setupType: string;
  notes: string;
  confluence: string;
};

const EMPTY_FORM: FormState = {
  ticker: "",
  side: "BUY",
  entry: "",
  stop: "",
  target1: "",
  target2: "",
  quantity: "",
  setupType: "",
  notes: "",
  confluence: "",
};

export function PaperTradingView({ draft, onDraftConsumed, currentPrice, onChanged }: Props) {
  const [account, setAccount] = useState<PaperAccountResponse | null>(null);
  const [trades, setTrades] = useState<PaperTrade[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [exitPrices, setExitPrices] = useState<Record<number, string>>({});
  const [resetForm, setResetForm] = useState({
    capital: "100000",
    risk: "1",
    dailyLoss: "3",
    maxPositions: "5",
    maxDrawdown: "10",
    minRr: "1.5",
    enforceSession: true,
  });

  const refresh = async () => {
    try {
      const [accountResult, tradesResult] = await Promise.all([
        api.getPaperAccount(),
        api.getPaperTrades(undefined, 100),
      ]);
      setAccount(accountResult);
      setTrades(tradesResult.items);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : "Paper account unavailable.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void refresh();
  }, []);

  useEffect(() => {
    if (!draft) return;
    setForm({
      ticker: draft.ticker,
      side: draft.setup.direction === "long" ? "BUY" : "SELL",
      entry: String(draft.setup.entry),
      stop: String(draft.setup.stop_loss),
      target1: String(draft.setup.target_1),
      target2: String(draft.setup.target_2),
      quantity: "",
      setupType: draft.setup.setup_type,
      notes: draft.setup.invalidation,
      confluence: String(draft.confluence),
    });
    setMessage("Order form prefilled from the decision card. Review every level before submitting.");
    onDraftConsumed();
  }, [draft, onDraftConsumed]);

  const openTrades = useMemo(() => trades.filter((trade) => trade.status === "open"), [trades]);
  const closedTrades = useMemo(() => trades.filter((trade) => trade.status === "closed"), [trades]);

  const riskPreview = useMemo(() => {
    const entry = Number(form.entry);
    const stop = Number(form.stop);
    const target = Number(form.target1);
    if (!Number.isFinite(entry) || !Number.isFinite(stop) || !Number.isFinite(target)) return null;
    const riskPerShare = Math.abs(entry - stop);
    const reward = Math.abs(target - entry);
    const rr = riskPerShare > 0 ? reward / riskPerShare : null;
    const equity = account?.equity ?? 0;
    const riskPct = account?.risk.risk_per_trade_pct ?? 1;
    const riskBudget = (equity * riskPct) / 100;
    const autoQty = riskPerShare > 0 ? Math.floor(riskBudget / riskPerShare) : 0;
    return { riskPerShare, rr, riskBudget, autoQty };
  }, [form.entry, form.stop, form.target1, account]);

  const update = (key: keyof FormState, value: string) =>
    setForm((previous) => ({ ...previous, [key]: value }));

  const submitOrder = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const entry = Number(form.entry);
      const stop = Number(form.stop);
      const target1 = Number(form.target1);
      const target2 = form.target2.trim() === "" ? null : Number(form.target2);
      const quantity = form.quantity.trim() === "" ? null : Number(form.quantity);
      if (!form.ticker.trim()) throw new Error("Ticker is required.");
      if (![entry, stop, target1].every((value) => Number.isFinite(value) && value > 0)) {
        throw new Error("Entry, stop and target 1 must be positive numbers.");
      }
      const result = await api.placePaperOrder({
        ticker: form.ticker.trim().toUpperCase(),
        side: form.side,
        entry_price: entry,
        stop_loss: stop,
        target_1: target1,
        target_2: target2,
        quantity,
        setup_type: form.setupType || null,
        confluence_score: form.confluence.trim() === "" ? null : Number(form.confluence),
        notes: form.notes || null,
      });
      setMessage(
        `Paper ${result.trade.side} opened: ${result.trade.quantity} × ${result.trade.ticker} @ ${formatNumber(
          result.trade.entry_price,
          2
        )}. No broker order was placed.`
      );
      setForm((previous) => ({ ...previous, quantity: "" }));
      await refresh();
      onChanged();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError(err instanceof Error ? err.message : "Order rejected.");
      }
    } finally {
      setBusy(false);
    }
  };

  const closeTrade = async (trade: PaperTrade, mode: "close" | "mark") => {
    const raw = exitPrices[trade.id];
    const price = raw?.trim() ? Number(raw) : currentPrice ?? trade.entry_price;
    if (!Number.isFinite(price) || price <= 0) {
      setError("Enter a valid price for this trade.");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      if (mode === "close") {
        const result = await api.closePaperTrade(trade.id, price, "manual");
        setMessage(
          `Closed ${trade.ticker} at ${formatNumber(price, 2)} · P&L ${formatNumber(
            result.trade.pnl,
            2
          )}.`
        );
      } else {
        const result = await api.markPaperTrade(trade.id, price);
        setMessage(
          result.closed
            ? `Mark closed the position on ${result.event}.`
            : `Marked ${trade.ticker} at ${formatNumber(price, 2)} · unrealised ${formatNumber(
                result.unrealized_pnl,
                2
              )}.`
        );
      }
      await refresh();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  const resetAccount = async () => {
    if (!window.confirm("Reset the paper account and delete all paper trades and journal entries?")) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.resetPaperAccount({
        initial_capital: Number(resetForm.capital),
        risk_per_trade_pct: Number(resetForm.risk),
        max_daily_loss_pct: Number(resetForm.dailyLoss),
        max_open_positions: Number(resetForm.maxPositions),
        max_drawdown_pct: Number(resetForm.maxDrawdown),
        min_risk_reward: Number(resetForm.minRr),
        enforce_session: resetForm.enforceSession,
      });
      setAccount(result);
      setTrades([]);
      setMessage("Paper account reset. Prior paper trades were deleted.");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : "Reset failed.");
    } finally {
      setBusy(false);
    }
  };

  if (loading && !account) {
    return (
      <section className="panel">
        <div className="panel-body">
          <div className="skeleton skeleton-hero" />
        </div>
      </section>
    );
  }

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="wallet" size={16} />
            Paper account
          </span>
          <div className="panel-actions">
            <span className="chip subtle">mode: {account?.mode ?? "paper"}</span>
            <span className="chip warn">
              <Icon name="lock" size={12} /> real money disabled
            </span>
            <button type="button" className="icon-btn sm" onClick={() => void refresh()} aria-label="Refresh paper account">
              <Icon name="refresh" size={14} />
            </button>
          </div>
        </div>
        <div className="panel-body">
          {error && (
            <div className="error-strip" role="alert">
              <Icon name="alert" size={16} />
              <span>{error}</span>
            </div>
          )}
          {message && (
            <div className="info-strip">
              <Icon name="checkCircle" size={16} />
              <span>{message}</span>
            </div>
          )}

          {account && (
            <>
              <div className="paper-kpis">
                <Kpi label="Equity" value={formatNumber(account.equity, 2)} hint="cash + open P&L" />
                <Kpi label="Cash" value={formatNumber(account.cash, 2)} hint="settled paper cash" />
                <Kpi
                  label="Realised today"
                  value={formatNumber(account.realized_pnl_today, 2)}
                  tone={account.realized_pnl_today >= 0 ? "up" : "down"}
                  hint={`${formatPct(account.daily_loss_pct, 2)} daily loss used`}
                />
                <Kpi
                  label="Open positions"
                  value={`${account.open_positions} / ${account.risk.max_open_positions}`}
                  hint="one per ticker"
                />
                <Kpi
                  label="Drawdown"
                  value={`${formatNumber(account.drawdown_pct, 2)}%`}
                  tone={account.drawdown_pct >= account.risk.max_drawdown_pct * 0.7 ? "warn" : "flat"}
                  hint={`limit ${account.risk.max_drawdown_pct}%`}
                />
                <Kpi label="Peak equity" value={formatNumber(account.peak_equity, 2)} hint="high-water mark" />
              </div>

              <div className={`risk-banner ${account.risk_status.trading_allowed ? "ok" : "blocked"}`}>
                <Icon name={account.risk_status.trading_allowed ? "checkCircle" : "alert"} size={16} />
                <div>
                  <strong>
                    {account.risk_status.trading_allowed
                      ? "Risk gates open for paper entries"
                      : "New paper entries are blocked"}
                  </strong>
                  <small>
                    {account.risk_status.blocked_reasons.length > 0
                      ? account.risk_status.blocked_reasons.join(" · ")
                      : `Cooldown: ${account.cooldown_until ? formatDateIst(account.cooldown_until) : "none"} · session enforcement ${
                          account.risk.enforce_session ? "on" : "off"
                        }`}
                  </small>
                </div>
              </div>
            </>
          )}
        </div>
      </section>

      <div className="paper-grid">
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="plus" size={16} />
              New simulated order
            </span>
            <span className="chip subtle">all gates enforced server-side</span>
          </div>
          <div className="panel-body">
            <div className="order-form">
              <label>
                <span>Ticker</span>
                <input
                  value={form.ticker}
                  onChange={(event) => update("ticker", event.target.value)}
                  placeholder="RELIANCE.NS"
                />
              </label>
              <label>
                <span>Side</span>
                <select
                  value={form.side}
                  onChange={(event) => update("side", event.target.value as "BUY" | "SELL")}
                >
                  <option value="BUY">BUY / long</option>
                  <option value="SELL">SELL / short</option>
                </select>
              </label>
              <label>
                <span>Entry</span>
                <input value={form.entry} onChange={(event) => update("entry", event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Stop loss</span>
                <input value={form.stop} onChange={(event) => update("stop", event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Target 1</span>
                <input value={form.target1} onChange={(event) => update("target1", event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Target 2</span>
                <input value={form.target2} onChange={(event) => update("target2", event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Quantity (blank = auto)</span>
                <input value={form.quantity} onChange={(event) => update("quantity", event.target.value)} inputMode="numeric" />
              </label>
              <label>
                <span>Confluence</span>
                <input value={form.confluence} onChange={(event) => update("confluence", event.target.value)} inputMode="numeric" />
              </label>
              <label className="span-2">
                <span>Setup type</span>
                <input value={form.setupType} onChange={(event) => update("setupType", event.target.value)} />
              </label>
              <label className="span-2">
                <span>Notes / invalidation</span>
                <input value={form.notes} onChange={(event) => update("notes", event.target.value)} />
              </label>
            </div>

            {riskPreview && (
              <div className="risk-preview">
                <span>
                  risk/share <strong className="num">{formatNumber(riskPreview.riskPerShare, 2)}</strong>
                </span>
                <span>
                  R:R <strong className="num">{formatNumber(riskPreview.rr, 2)}</strong>
                </span>
                <span>
                  risk budget <strong className="num">{formatNumber(riskPreview.riskBudget, 2)}</strong>
                </span>
                <span>
                  auto qty <strong className="num">{formatInteger(riskPreview.autoQty)}</strong>
                </span>
                {riskPreview.rr != null && riskPreview.rr < (account?.risk.min_risk_reward ?? 1.5) && (
                  <span className="chip down">below minimum R:R</span>
                )}
              </div>
            )}

            <div className="order-actions">
              <button type="button" className="btn btn-primary" onClick={() => void submitOrder()} disabled={busy}>
                <Icon name="wallet" size={15} />
                Submit paper order
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setForm(EMPTY_FORM)}>
                Clear form
              </button>
              <span className="chip subtle">
                <Icon name="shield" size={12} />
                Simulated fill only
              </span>
            </div>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="settings" size={16} />
              Account limits
            </span>
          </div>
          <div className="panel-body">
            <div className="reset-form">
              <label>
                <span>Initial capital</span>
                <input
                  value={resetForm.capital}
                  onChange={(event) => setResetForm({ ...resetForm, capital: event.target.value })}
                  inputMode="numeric"
                />
              </label>
              <label>
                <span>Risk / trade %</span>
                <input
                  value={resetForm.risk}
                  onChange={(event) => setResetForm({ ...resetForm, risk: event.target.value })}
                  inputMode="decimal"
                />
              </label>
              <label>
                <span>Max daily loss %</span>
                <input
                  value={resetForm.dailyLoss}
                  onChange={(event) => setResetForm({ ...resetForm, dailyLoss: event.target.value })}
                  inputMode="decimal"
                />
              </label>
              <label>
                <span>Max open positions</span>
                <input
                  value={resetForm.maxPositions}
                  onChange={(event) => setResetForm({ ...resetForm, maxPositions: event.target.value })}
                  inputMode="numeric"
                />
              </label>
              <label>
                <span>Max drawdown %</span>
                <input
                  value={resetForm.maxDrawdown}
                  onChange={(event) => setResetForm({ ...resetForm, maxDrawdown: event.target.value })}
                  inputMode="decimal"
                />
              </label>
              <label>
                <span>Min risk/reward</span>
                <input
                  value={resetForm.minRr}
                  onChange={(event) => setResetForm({ ...resetForm, minRr: event.target.value })}
                  inputMode="decimal"
                />
              </label>
              <label className="checkbox-row span-2">
                <input
                  type="checkbox"
                  checked={resetForm.enforceSession}
                  onChange={(event) => setResetForm({ ...resetForm, enforceSession: event.target.checked })}
                />
                <span>Restrict new entries to the NSE session (09:15–15:30 IST, Mon–Fri)</span>
              </label>
            </div>
            <button type="button" className="btn btn-ghost" onClick={() => void resetAccount()} disabled={busy}>
              <Icon name="refresh" size={14} />
              Reset account &amp; delete paper trades
            </button>
            <p className="muted small">
              Resetting is destructive for the paper book only. It never touches the model, real
              orders or market data.
            </p>
          </div>
        </section>
      </div>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="layers" size={16} />
            Open positions
          </span>
          <span className="chip subtle">{openTrades.length} open</span>
        </div>
        <div className="panel-body">
          {openTrades.length === 0 ? (
            <p className="muted small">No open paper positions. Orders are only accepted when every risk gate passes.</p>
          ) : (
            <div className="trade-table" role="table" aria-label="Open paper trades">
              <div className="trade-head" role="row">
                <span>Ticker</span>
                <span>Side</span>
                <span>Qty</span>
                <span>Entry</span>
                <span>Stop</span>
                <span>T1 / T2</span>
                <span>R:R</span>
                <span>Opened</span>
                <span>Price / action</span>
              </div>
              {openTrades.map((trade) => (
                <div key={trade.id} className="trade-row" role="row">
                  <span>
                    <strong>{trade.ticker}</strong>
                    <small>{trade.setup_type ?? "manual"}</small>
                  </span>
                  <span className={`chip ${trade.side === "long" ? "up" : "down"}`}>{trade.side}</span>
                  <span className="num">{formatInteger(trade.quantity)}</span>
                  <span className="num">{formatNumber(trade.entry_price, 2)}</span>
                  <span className="num down">{formatNumber(trade.stop_loss, 2)}</span>
                  <span className="num small">
                    {formatNumber(trade.target_1, 2)}
                    {trade.target_2 != null ? ` / ${formatNumber(trade.target_2, 2)}` : ""}
                  </span>
                  <span className="num">{formatNumber(trade.risk_reward, 2)}</span>
                  <span className="small">{formatDateIst(trade.opened_at)}</span>
                  <span className="trade-actions">
                    <input
                      value={exitPrices[trade.id] ?? (currentPrice != null ? String(currentPrice) : "")}
                      onChange={(event) =>
                        setExitPrices((previous) => ({ ...previous, [trade.id]: event.target.value }))
                      }
                      inputMode="decimal"
                      placeholder="price"
                    />
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() => void closeTrade(trade, "mark")}
                      disabled={busy}
                    >
                      Mark
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() => void closeTrade(trade, "close")}
                      disabled={busy}
                    >
                      Close
                    </button>
                  </span>
                </div>
              ))}
            </div>
          )}
          <p className="muted small">
            Mark checks the input against the stop and first target; a breach closes the trade. Close
            exits at the price you enter. Prices are not invented.
          </p>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="receipt" size={16} />
            Recent journal
          </span>
          <span className="chip subtle">{closedTrades.length} closed trades</span>
        </div>
        <div className="panel-body">
          {account?.journal.length ? (
            <div className="journal-list">
              {account.journal.slice(0, 12).map((entry) => (
                <div key={entry.id} className="journal-row">
                  <span className={`chip ${entry.event_type.includes("reject") ? "down" : "subtle"}`}>
                    {entry.event_type}
                  </span>
                  <div>
                    <strong>{entry.message}</strong>
                    <small>
                      {entry.rule ?? "—"} · {formatDateIst(entry.created_at)}
                    </small>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="muted small">No journal entries yet.</p>
          )}
        </div>
      </section>
    </>
  );
}

function Kpi({
  label,
  value,
  hint,
  tone = "flat",
}: {
  label: string;
  value: string;
  hint: string;
  tone?: "up" | "down" | "warn" | "flat";
}) {
  return (
    <div className="paper-kpi">
      <span>{label}</span>
      <strong className={`num ${tone}`}>{value}</strong>
      <small>{hint}</small>
    </div>
  );
}
