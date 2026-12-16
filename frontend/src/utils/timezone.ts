export type MarketTimezone = {
  iana: string;
  label: string;
  marketHoursNote: string;
};

const INDIA_INDEX_TICKERS = new Set(["^NSEI", "^BSESN", "^NSEBANK", "^CNXIT"]);

export function isIndianTicker(ticker?: string | null): boolean {
  const t = (ticker ?? "").trim().toUpperCase();
  if (!t) return false;
  return t.endsWith(".NS") || t.endsWith(".BO") || INDIA_INDEX_TICKERS.has(t);
}

export function getMarketTimezone(ticker?: string | null): MarketTimezone {
  if (isIndianTicker(ticker)) {
    return {
      iana: "Asia/Kolkata",
      label: "IST",
      marketHoursNote: "IST (NSE/BSE 9:15 AM – 3:30 PM IST)",
    };
  }
  return {
    iana: "America/New_York",
    label: "ET",
    marketHoursNote: "ET (US 9:30 AM – 4:00 PM ET)",
  };
}

export function formatChartAxisTime(unixSeconds: number, tz: MarketTimezone): string {
  return new Date(unixSeconds * 1000).toLocaleTimeString("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
    timeZone: tz.iana,
  });
}

export function formatChartCrosshairTime(unixSeconds: number, tz: MarketTimezone): string {
  const formatted = new Date(unixSeconds * 1000).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
    timeZone: tz.iana,
  });
  return `${formatted} ${tz.label}`;
}

export function formatGeneratedTimestamp(isoTimestamp: string, tz: MarketTimezone): string {
  const ms = Date.parse(isoTimestamp);
  if (!Number.isFinite(ms)) return isoTimestamp;
  const formatted = new Date(ms).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
    timeZone: tz.iana,
  });
  return `${formatted} ${tz.label}`;
}
