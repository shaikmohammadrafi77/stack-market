import { useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type PaperAccountResponse,
  type PaperJournalEntry,
  type PaperTrade,
} from "../api/client";
import { formatPct } from "../utils/format";
import { formatDateIst, formatInteger, formatNumber } from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  refreshKey: number;
  onOpenTrades: () => void;
};

type Tab = "all" | "open" | "closed";

export function TradeHistoryView({ refreshKey, onOpenTrades }: Props) {
  const [account, setAccount] = useState<PaperAccountResponse | null>(null);
  const [trades, setTrades] = useState<PaperTrade[]>([]);
  const [journal, setJournal] = useState<PaperJournalEntry[]>([]);
  const [tab, setTab] = useState<Tab>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([api.getPaperAccount(), api.getPaperTrades(undefined, 500), api.getPaperJournal(200)])
      .then(([accountResult, tradesResult, journalResult]) => {
        if (!active) return;
        setAccount(accountResult);
        setTrades(tradesResult.items);
        setJournal(journalResult.items);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : "History unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refreshKey]);

  const filtered = useMemo(() => {
    if (tab === "all") return trades;
    return trades.filter((trade) => trade.status === tab);
  }, [trades, tab]);

  const exportCsv = () => {
    const header = [
      "id",
      "ticker",
      "side",
      "quantity",
      "entry_price",
      "stop_loss",
      "target_1",
      "target_2",
      "status",
      "exit_price",
      "exit_reason",
      "pnl",
      "pnl_pct",
      "opened_at",
      "closed_at",
    ];
    const rows = trades.map((trade) =>
      [
        trade.id,
        trade.ticker,
        trade.side,
        trade.quantity,
        trade.entry_price,
        trade.stop_loss,
        trade.target_1,
        trade.target_2 ?? "",
        trade.status,
        trade.exit_price ?? "",
        trade.exit_reason ?? "",
        trade.pnl ?? "",
        trade.pnl_pct ?? "",
        trade.opened_at,
        trade.closed_at ?? "",
      ]
        .map((value) => `"${String(value).replace(/"/g, '""')}"`)
        .join(",")
    );
    const blob = new Blob([[header.join(","), ...rows].join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `paper-trades-${new Date().toISOString().slice(0, 10)}.csv`;
    link.click();
    URL.revokeObjectURL(url);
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

  const performance = account?.performance;

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="receipt" size={16} />
            Paper performance
          </span>
          <div className="panel-actions">
            <span className="chip subtle">closed trades only</span>
            <button type="button" className="btn btn-sm btn-ghost" onClick={exportCsv} disabled={trades.length === 0}>
              <Icon name="external" size={13} />
              Export CSV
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
          {performance && (
            <div className="performance-grid">
              <Metric label="Trades" value={formatInteger(performance.trades)} />
              <Metric label="Win rate" value={performance.win_rate == null ? "—" : `${formatNumber(performance.win_rate, 1)}%`} />
              <Metric label="Profit factor" value={formatNumber(performance.profit_factor, 2)} />
              <Metric label="Expectancy" value={formatNumber(performance.expectancy, 2)} />
              <Metric label="Avg win" value={formatNumber(performance.avg_win, 2)} tone="up" />
              <Metric label="Avg loss" value={formatNumber(performance.avg_loss, 2)} tone="down" />
              <Metric
                label="Total P&L"
                value={formatNumber(performance.total_pnl, 2)}
                tone={performance.total_pnl >= 0 ? "up" : "down"}
              />
              <Metric label="Total return" value={formatPct(performance.total_return_pct, 2)} />
              <Metric label="Max drawdown" value={`${formatNumber(performance.max_drawdown_pct, 2)}%`} tone="warn" />
              <Metric label="Trade-level Sharpe" value={formatNumber(performance.sharpe_trade_level, 2)} />
              <Metric label="Trade-level Sortino" value={formatNumber(performance.sortino_trade_level, 2)} />
              <Metric label="Avg R:R" value={formatNumber(performance.avg_risk_reward, 2)} />
            </div>
          )}
          <p className="muted small">
            {performance?.note ??
              "Statistics are computed from closed paper trades only. They are not a forecast and not an annualised fund track record."}
          </p>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="watchlist" size={16} />
            Trades
          </span>
          <div className="tabs mini">
            {(["all", "open", "closed"] as const).map((value) => (
              <button
                key={value}
                type="button"
                className={`tab${tab === value ? " active" : ""}`}
                onClick={() => setTab(value)}
              >
                {value}
                {value !== "all" ? ` · ${trades.filter((trade) => trade.status === value).length}` : ""}
              </button>
            ))}
          </div>
        </div>
        <div className="panel-body">
          {filtered.length === 0 ? (
            <div className="empty-chart compact">
              <strong>No {tab === "all" ? "" : `${tab} `}paper trades</strong>
              <p>
                Open a simulated position from the Paper Trading view; every order is subject to the
                risk gates.
              </p>
              <button type="button" className="btn btn-primary btn-sm" onClick={onOpenTrades}>
                <Icon name="wallet" size={14} />
                Open Paper Trading
              </button>
            </div>
          ) : (
            <div className="trade-table history" role="table" aria-label="Paper trade history">
              <div className="trade-head" role="row">
                <span>#</span>
                <span>Ticker</span>
                <span>Side</span>
                <span>Qty</span>
                <span>Entry → exit</span>
                <span>P&L</span>
                <span>P&L %</span>
                <span>Exit reason</span>
                <span>Opened</span>
                <span>Closed</span>
              </div>
              {filtered.map((trade) => (
                <div key={trade.id} className="trade-row" role="row">
                  <span className="num muted">{trade.id}</span>
                  <span>
                    <strong>{trade.ticker}</strong>
                    <small>{trade.setup_type ?? "manual"}</small>
                  </span>
                  <span className={`chip ${trade.side === "long" ? "up" : "down"}`}>{trade.side}</span>
                  <span className="num">{formatInteger(trade.quantity)}</span>
                  <span className="num">
                    {formatNumber(trade.entry_price, 2)} → {trade.exit_price == null ? "open" : formatNumber(trade.exit_price, 2)}
                  </span>
                  <span className={`num ${trade.pnl == null ? "muted" : trade.pnl >= 0 ? "up" : "down"}`}>
                    {formatNumber(trade.pnl, 2)}
                  </span>
                  <span className={`num ${trade.pnl_pct == null ? "muted" : trade.pnl_pct >= 0 ? "up" : "down"}`}>
                    {trade.pnl_pct == null ? "—" : formatPct(trade.pnl_pct, 2)}
                  </span>
                  <span className="small">{trade.exit_reason ?? "—"}</span>
                  <span className="small">{formatDateIst(trade.opened_at)}</span>
                  <span className="small">{trade.closed_at ? formatDateIst(trade.closed_at) : "—"}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <span className="panel-title">
            <Icon name="clock" size={16} />
            Audit journal
          </span>
          <span className="chip subtle">{journal.length} events</span>
        </div>
        <div className="panel-body">
          {journal.length === 0 ? (
            <p className="muted small">No journal events yet.</p>
          ) : (
            <div className="journal-list">
              {journal.map((entry) => (
                <div key={entry.id} className="journal-row">
                  <span className={`chip ${entry.event_type.includes("reject") ? "down" : "subtle"}`}>
                    {entry.event_type}
                  </span>
                  <div>
                    <strong>{entry.message}</strong>
                    <small>
                      {entry.rule ? `rule: ${entry.rule} · ` : ""}
                      {entry.trade_id != null ? `trade #${entry.trade_id} · ` : ""}
                      {formatDateIst(entry.created_at)}
                    </small>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </>
  );
}

function Metric({
  label,
  value,
  tone = "flat",
}: {
  label: string;
  value: string;
  tone?: "up" | "down" | "warn" | "flat";
}) {
  return (
    <div className="performance-cell">
      <span>{label}</span>
      <strong className={`num ${tone}`}>{value}</strong>
    </div>
  );
}
