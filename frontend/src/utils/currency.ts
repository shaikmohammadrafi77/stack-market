const CURRENCY_LOCALES: Record<string, string> = {
  USD: "en-US",
  INR: "en-IN",
};

export function formatPrice(value: number, currency?: string | null): string {
  if (!Number.isFinite(value)) return "-";

  const code = typeof currency === "string" ? currency.trim().toUpperCase() : "";
  if (!code) {
    return new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value);
  }

  const locale = CURRENCY_LOCALES[code] ?? "en-US";
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency: code,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value);
  } catch {
    return new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value);
  }
}

export function formatSignedPrice(delta: number, currency?: string | null): string {
  if (!Number.isFinite(delta)) return "-";
  const sign = delta >= 0 ? "+" : "-";
  return `${sign}${formatPrice(Math.abs(delta), currency)}`;
}
