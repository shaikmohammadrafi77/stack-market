import { useEffect, useMemo, useRef, useState } from "react";
import type { HealthResponse, PredictionResponse } from "../api/client";
import { formatPct, formatIstClock, isNseMarketOpen } from "../utils/format";
import { formatPrice } from "../utils/currency";
import { getTickerMeta, SEARCHABLE_TICKERS } from "../utils/tickers";
import type { QuoteInfo } from "../utils/quotes";
import { Icon } from "./icons";

type Props = {
  ticker: string;
  loading: boolean;
  quotes: Record<string, QuoteInfo>;
  health: HealthResponse | null;
  prediction: PredictionResponse | null;
  onSelect: (ticker: string) => void;
  onMenu: () => void;
};

type Notice = {
  tone: "ok" | "warn" | "danger";
  title: string;
  body: string;
};

function useOutsideClose<T extends HTMLElement>(onClose: () => void) {
  const ref = useRef<T | null>(null);

  useEffect(() => {
    const handler = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) onClose();
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [onClose]);

  return ref;
}

export function TopNav({ ticker, loading, quotes, health, prediction, onSelect, onMenu }: Props) {
  const [now, setNow] = useState(() => new Date());
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [noticesOpen, setNoticesOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        setSearchOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const searchRef = useOutsideClose<HTMLDivElement>(() => setSearchOpen(false));
  const noticesRef = useOutsideClose<HTMLDivElement>(() => setNoticesOpen(false));
  const profileRef = useOutsideClose<HTMLDivElement>(() => setProfileOpen(false));

  const results = useMemo(() => {
    const normalized = query.trim().toUpperCase();
    const pool = SEARCHABLE_TICKERS.map((ticker) => ({
      ...getTickerMeta(ticker),
      ticker,
    }));

    if (!normalized) return pool.slice(0, 8);
    return pool
      .filter(
        (item) =>
          item.ticker.includes(normalized) ||
          item.symbol.toUpperCase().includes(normalized) ||
          item.name.toUpperCase().includes(normalized) ||
          item.exchange.toUpperCase().includes(normalized)
      )
      .slice(0, 8);
  }, [query]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  const clock = formatIstClock(now);
  const marketOpen = isNseMarketOpen(now);

  const pick = (symbol: string) => {
    onSelect(symbol);
    setQuery("");
    setSearchOpen(false);
    inputRef.current?.blur();
  };

  const notices: Notice[] = [
    {
      tone: health?.status === "ok" ? "ok" : "warn",
      title: health?.status === "ok" ? "Market data API connected" : "API status unavailable",
      body:
        health?.status === "ok"
          ? `${health.env} environment · database ${
              health.database_configured ? "configured" : "local fallback"
            }`
          : "The health endpoint did not respond. Predictions may be unavailable.",
    },
  ];

  if (prediction) {
    notices.push({
      tone: "ok",
      title: `Forecast ready for ${prediction.ticker}`,
      body: `${prediction.horizon_minutes}-minute target ${formatPrice(
        prediction.predicted_close,
        prediction.currency
      )} (${formatPct(prediction.predicted_change_pct)}) via ${prediction.data_source}.`,
    });
    if (!prediction.validated) {
      notices.push({
        tone: "warn",
        title: "Model is not validated",
        body: "The served model has not been validated on unseen data. Treat forecasts as experimental.",
      });
    }
  }

  const hasWarning = notices.some((notice) => notice.tone !== "ok");

  return (
    <header className="topnav">
      <button type="button" className="icon-btn menu-btn" onClick={onMenu} aria-label="Open navigation">
        <Icon name="menu" size={20} />
      </button>

      <div className="search" ref={searchRef}>
        <div className={`search-field${searchOpen ? " focused" : ""}`}>
          <Icon name="search" size={17} className="search-icon" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setSearchOpen(true);
            }}
            onFocus={() => setSearchOpen(true)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setSearchOpen(true);
                setActiveIndex((index) => Math.min(index + 1, results.length - 1));
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                setActiveIndex((index) => Math.max(index - 1, 0));
              } else if (event.key === "Enter") {
                event.preventDefault();
                const match = results[activeIndex];
                if (match) pick(match.ticker);
                else if (query.trim()) pick(query.trim().toUpperCase());
              } else if (event.key === "Escape") {
                setSearchOpen(false);
                inputRef.current?.blur();
              }
            }}
            placeholder={`Search stocks, indices — current: ${ticker}`}
            aria-label="Search stocks"
            role="combobox"
            aria-expanded={searchOpen}
            aria-controls="search-results"
            aria-autocomplete="list"
            aria-activedescendant={
              searchOpen && results[activeIndex] ? `search-option-${results[activeIndex].ticker}` : undefined
            }
            autoComplete="off"
            spellCheck={false}
          />
          <kbd className="search-kbd">Ctrl K</kbd>
          {loading && <span className="search-spinner" aria-label="Loading" />}
        </div>

        {searchOpen && (
          <div className="search-results" id="search-results" role="listbox">
            <span className="search-results-label">{query.trim() ? "Matches" : "Popular symbols"}</span>
            {results.length === 0 ? (
              <p className="search-empty">No tracked symbol matches “{query.trim()}”. Press Enter to try it anyway.</p>
            ) : (
              results.map((item, index) => {
                const quote = quotes[item.ticker];
                const change = quote?.changePct ?? null;
                const direction = change == null ? "flat" : change >= 0 ? "up" : "down";
                return (
                  <button
                    key={item.ticker}
                    id={`search-option-${item.ticker}`}
                    type="button"
                    role="option"
                    aria-selected={index === activeIndex}
                    className={`search-option${index === activeIndex ? " active" : ""}`}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => pick(item.ticker)}
                  >
                    <span className="search-option-icon">
                      <Icon name={item.ticker.startsWith("^") ? "overview" : "analysis"} size={15} />
                    </span>
                    <span className="search-option-main">
                      <strong>{item.symbol}</strong>
                      <small>
                        {item.name} · {item.exchange}
                      </small>
                    </span>
                    <span className="search-option-quote">
                      <span>{quote ? formatPrice(quote.last, quote.currency) : "—"}</span>
                      <small className={direction}>
                        {change == null ? "—" : formatPct(change)}
                      </small>
                    </span>
                  </button>
                );
              })
            )}
          </div>
        )}
      </div>

      <div className="topnav-right">
        <span className={`market-status${marketOpen ? " open" : " closed"}`}>
          <span className="status-dot" aria-hidden="true" />
          {marketOpen ? "NSE Open" : "NSE Closed"}
          <small>IST</small>
        </span>

        <span className="topnav-clock" aria-label="Current date and time in India">
          <span className="clock-date">{clock.date}</span>
          <span className="clock-time">{clock.time}</span>
        </span>

        <div className="dropdown" ref={noticesRef}>
          <button
            type="button"
            className={`icon-btn${noticesOpen ? " active" : ""}`}
            aria-label="Notifications"
            aria-expanded={noticesOpen}
            onClick={() => {
              setNoticesOpen((open) => !open);
              setProfileOpen(false);
            }}
          >
            <Icon name="bell" size={19} />
            {hasWarning && <span className="icon-dot" aria-hidden="true" />}
          </button>

          {noticesOpen && (
            <div className="dropdown-panel notices-panel">
              <div className="dropdown-head">
                <strong>Notifications</strong>
                <span className="chip subtle">{notices.length}</span>
              </div>
              {notices.map((notice) => (
                <div key={notice.title} className={`notice ${notice.tone}`}>
                  <span className="notice-icon">
                    <Icon
                      name={
                        notice.tone === "ok"
                          ? "checkCircle"
                          : notice.tone === "warn"
                          ? "alert"
                          : "alert"
                      }
                      size={15}
                    />
                  </span>
                  <span>
                    <strong>{notice.title}</strong>
                    <small>{notice.body}</small>
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="dropdown" ref={profileRef}>
          <button
            type="button"
            className={`profile-btn${profileOpen ? " active" : ""}`}
            aria-label="User menu"
            aria-expanded={profileOpen}
            onClick={() => {
              setProfileOpen((open) => !open);
              setNoticesOpen(false);
            }}
          >
            <span className="avatar" aria-hidden="true">
              AN
            </span>
            <span className="profile-copy">
              <strong>Analyst</strong>
              <small>Local session</small>
            </span>
            <Icon name="chevronDown" size={15} />
          </button>

          {profileOpen && (
            <div className="dropdown-panel profile-panel">
              <div className="profile-summary">
                <span className="avatar large" aria-hidden="true">
                  AN
                </span>
                <span>
                  <strong>Analyst</strong>
                  <small>Prediction-only workspace</small>
                </span>
              </div>
              <div className="profile-row">
                <Icon name="layers" size={15} />
                <span>Mode</span>
                <strong>Research</strong>
              </div>
              <div className="profile-row">
                <Icon name="database" size={15} />
                <span>Data</span>
                <strong>{prediction?.data_source ?? "Awaiting API"}</strong>
              </div>
              <div className="profile-row">
                <Icon name="shield" size={15} />
                <span>Execution</span>
                <strong>Disabled</strong>
              </div>
              <p className="profile-note">No brokerage account is connected. No orders can be placed.</p>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
