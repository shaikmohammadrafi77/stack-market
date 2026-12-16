export type TickerMeta = {
  symbol: string;
  name: string;
  exchange: string;
};

/**
 * Display metadata only (company names and exchange labels).
 * Prices and changes always come from the API.
 */
export const TICKER_META: Record<string, TickerMeta> = {
  AAPL: { symbol: "AAPL", name: "Apple Inc.", exchange: "NASDAQ" },
  MSFT: { symbol: "MSFT", name: "Microsoft Corp.", exchange: "NASDAQ" },
  GOOGL: { symbol: "GOOGL", name: "Alphabet Inc.", exchange: "NASDAQ" },
  AMZN: { symbol: "AMZN", name: "Amazon.com Inc.", exchange: "NASDAQ" },
  TSLA: { symbol: "TSLA", name: "Tesla Inc.", exchange: "NASDAQ" },
  NVDA: { symbol: "NVDA", name: "NVIDIA Corp.", exchange: "NASDAQ" },
  "RELIANCE.NS": { symbol: "RELIANCE", name: "Reliance Industries", exchange: "NSE" },
  "TCS.NS": { symbol: "TCS", name: "Tata Consultancy Services", exchange: "NSE" },
  "INFY.NS": { symbol: "INFY", name: "Infosys Ltd.", exchange: "NSE" },
  "HDFCBANK.NS": { symbol: "HDFCBANK", name: "HDFC Bank Ltd.", exchange: "NSE" },
  "^NSEI": { symbol: "NIFTY 50", name: "Nifty 50 Index", exchange: "NSE" },
  "^BSESN": { symbol: "SENSEX", name: "BSE Sensex", exchange: "BSE" },
};

export const SEARCHABLE_TICKERS = Object.keys(TICKER_META);

export function getTickerMeta(ticker?: string | null): TickerMeta {
  const upper = (ticker ?? "").trim().toUpperCase();
  const known = TICKER_META[upper];
  if (known) return known;

  if (upper.startsWith("^")) {
    return { symbol: upper || "INDEX", name: "Market index", exchange: "INDEX" };
  }
  if (upper.endsWith(".NS")) {
    return { symbol: upper.slice(0, -3), name: upper.slice(0, -3), exchange: "NSE" };
  }
  if (upper.endsWith(".BO")) {
    return { symbol: upper.slice(0, -3), name: upper.slice(0, -3), exchange: "BSE" };
  }
  return { symbol: upper || "—", name: upper || "Unknown symbol", exchange: "US" };
}
