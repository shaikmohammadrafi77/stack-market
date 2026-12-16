import { useEffect, useMemo, useState } from "react";
import { api, ApiError, type RiskConfigResponse } from "../api/client";
import { formatInteger, formatNumber } from "../utils/trading";
import { Icon } from "./icons";

type Props = {
  refreshKey: number;
};

export function RiskView({ refreshKey }: Props) {
  const [config, setConfig] = useState<RiskConfigResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [equity, setEquity] = useState("100000");
  const [riskPct, setRiskPct] = useState("1");
  const [entry, setEntry] = useState("100");
  const [stop, setStop] = useState("95");
  const [target, setTarget] = useState("107.5");

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .getRiskConfig()
      .then((result) => {
        if (!active) return;
        setConfig(result);
        setEquity(String(result.equity));
        setRiskPct(String(result.limits.risk_per_trade_pct));
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : "Risk config unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refreshKey]);

  const sizing = useMemo(() => {
    const equityValue = Number(equity);
    const riskValue = Number(riskPct);
    const entryValue = Number(entry);
    const stopValue = Number(stop);
    const targetValue = Number(target);
    if (![equityValue, riskValue, entryValue, stopValue].every((value) => Number.isFinite(value))) {
      return null;
    }
    const riskPerShare = Math.abs(entryValue - stopValue);
    const riskBudget = (equityValue * riskValue) / 100;
    const quantity = riskPerShare > 0 ? Math.floor(riskBudget / riskPerShare) : 0;
    const positionValue = quantity * entryValue;
    const rr =
      Number.isFinite(targetValue) && riskPerShare > 0
        ? Math.abs(targetValue - entryValue) / riskPerShare
        : null;
    return { riskPerShare, riskBudget, quantity, positionValue, rr };
  }, [equity, riskPct, entry, stop, target]);

  if (loading && !config) {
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
            <Icon name="shield" size={16} />
            Risk limits
          </span>
          <div className="panel-actions">
            <span className="chip down">
              <Icon name="lock" size={12} /> real-money execution disabled
            </span>
            <span className={`chip ${config?.status.trading_allowed ? "up" : "warn"}`}>
              {config?.status.trading_allowed ? "entries allowed" : "entries blocked"}
            </span>
          </div>
        </div>
        <div className="panel-body">
          {error && (
            <div className="error-strip" role="alert">
              <Icon name="alert" size={16} />
              <span>{error}</span>
            </div>
          )}
          {config && (
            <>
              <div className="risk-grid">
                <Limit label="Risk per trade" value={`${config.limits.risk_per_trade_pct}%`} hint="of current equity" />
                <Limit label="Max daily loss" value={`${config.limits.max_daily_loss_pct}%`} hint="blocks new entries" />
                <Limit label="Max open positions" value={formatInteger(config.limits.max_open_positions)} hint="one per ticker" />
                <Limit label="Max drawdown" value={`${config.limits.max_drawdown_pct}%`} hint="from peak equity" />
                <Limit label="Minimum risk/reward" value={formatNumber(config.limits.min_risk_reward, 2)} hint="orders below are rejected" />
                <Limit label="Cooldown" value={`${config.limits.cooldown_minutes} min`} hint="after consecutive losses" />
                <Limit label="Session restriction" value={config.limits.enforce_session ? "on" : "off"} hint="09:15–15:30 IST, Mon–Fri" />
                <Limit label="Mode" value={config.mode} hint="simulated fills only" />
              </div>

              <div className="paper-kpis compact">
                <div className="paper-kpi">
                  <span>Current equity</span>
                  <strong className="num">{formatNumber(config.equity, 2)}</strong>
                  <small>paper account</small>
                </div>
                <div className="paper-kpi">
                  <span>Daily loss used</span>
                  <strong className="num">{formatNumber(config.daily_loss_pct, 2)}%</strong>
                  <small>of {config.limits.max_daily_loss_pct}% limit</small>
                </div>
                <div className="paper-kpi">
                  <span>Drawdown</span>
                  <strong className="num">{formatNumber(config.drawdown_pct, 2)}%</strong>
                  <small>of {config.limits.max_drawdown_pct}% limit</small>
                </div>
                <div className="paper-kpi">
                  <span>Open positions</span>
                  <strong className="num">
                    {config.open_positions} / {config.limits.max_open_positions}
                  </strong>
                  <small>hard cap</small>
                </div>
              </div>

              {config.status.blocked_reasons.length > 0 && (
                <div className="risk-banner blocked">
                  <Icon name="alert" size={16} />
                  <div>
                    <strong>Blocked right now</strong>
                    <small>{config.status.blocked_reasons.join(" · ")}</small>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </section>

      <div className="risk-calc-grid">
        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="cpu" size={16} />
              Position sizing calculator
            </span>
            <span className="chip subtle">same formula as the server</span>
          </div>
          <div className="panel-body">
            <div className="sizing-form">
              <label>
                <span>Equity</span>
                <input value={equity} onChange={(event) => setEquity(event.target.value)} inputMode="numeric" />
              </label>
              <label>
                <span>Risk %</span>
                <input value={riskPct} onChange={(event) => setRiskPct(event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Entry</span>
                <input value={entry} onChange={(event) => setEntry(event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Stop loss</span>
                <input value={stop} onChange={(event) => setStop(event.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>Target</span>
                <input value={target} onChange={(event) => setTarget(event.target.value)} inputMode="decimal" />
              </label>
            </div>
            {sizing ? (
              <div className="sizing-output">
                <div>
                  <span>Quantity</span>
                  <strong className="num">{formatInteger(sizing.quantity)}</strong>
                </div>
                <div>
                  <span>Risk / share</span>
                  <strong className="num">{formatNumber(sizing.riskPerShare, 2)}</strong>
                </div>
                <div>
                  <span>Risk budget</span>
                  <strong className="num">{formatNumber(sizing.riskBudget, 2)}</strong>
                </div>
                <div>
                  <span>Position value</span>
                  <strong className="num">{formatNumber(sizing.positionValue, 2)}</strong>
                </div>
                <div>
                  <span>Risk / reward</span>
                  <strong
                    className={`num ${
                      sizing.rr == null
                        ? "muted"
                        : sizing.rr >= (config?.limits.min_risk_reward ?? 1.5)
                          ? "up"
                          : "down"
                    }`}
                  >
                    {formatNumber(sizing.rr, 2)}
                  </strong>
                </div>
              </div>
            ) : (
              <p className="muted small">Enter numeric equity, entry and stop to size a trade.</p>
            )}
            <p className="muted small">
              Sizing uses integer shares. Cash, maximum open positions, duplicate-ticker, daily-loss,
              drawdown, cooldown, stop-side and R:R checks are all enforced server-side; the
              calculator does not bypass them.
            </p>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <span className="panel-title">
              <Icon name="checkCircle" size={16} />
              Rules applied to every order
            </span>
          </div>
          <div className="panel-body">
            <ul className="rule-list">
              {(config?.rules ?? []).map((rule) => (
                <li key={rule}>{rule}</li>
              ))}
              <li>No averaging down: a second position in the same ticker is rejected.</li>
              <li>Rejections are journalled with a stable rule code, never silently ignored.</li>
              <li>Paper mode is the default and the only execution path shipped in this build.</li>
            </ul>
          </div>
        </section>
      </div>
    </>
  );
}

function Limit({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="limit-cell">
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{hint}</small>
    </div>
  );
}
