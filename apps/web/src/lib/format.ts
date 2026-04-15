/**
 * Locale-aware formatting utilities for currency, dates, and numbers.
 * All backed by Intl.NumberFormat / Intl.DateTimeFormat.
 */

/** Format a monetary value with full precision.
 *  fmtCurrency(1234.56, "GBP", "en-GB") → "£1,234.56"
 *  fmtCurrency(1234.56, "EUR", "de-DE") → "1.234,56 €"
 */
export function fmtCurrency(
  value: number,
  currency = "USD",
  locale = "en-US",
  opts?: { maximumFractionDigits?: number; minimumFractionDigits?: number },
): string {
  // Intl.NumberFormat throws RangeError if minimumFractionDigits > maximumFractionDigits.
  // Default both to 2, but if the caller passes only `maximumFractionDigits` and it's
  // less than 2, clamp `minimumFractionDigits` to match so we never violate the invariant.
  const maxFrac = opts?.maximumFractionDigits ?? 2;
  const minFracRaw = opts?.minimumFractionDigits ?? 2;
  const minFrac = Math.min(minFracRaw, maxFrac);
  // Also clamp both into the Intl-spec-allowed [0, 20] range.
  const maxClamped = Math.max(0, Math.min(20, maxFrac));
  const minClamped = Math.max(0, Math.min(maxClamped, minFrac));
  // Guard against non-finite `value` — Intl.NumberFormat returns "NaN" text but
  // `undefined`/non-numbers coerce unpredictably across engines.
  const n = Number.isFinite(value) ? value : 0;
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: minClamped,
    maximumFractionDigits: maxClamped,
  }).format(n);
}

/** Compact currency for large values.
 *  fmtCurrencyCompact(1_500_000, "USD", "en-US") → "$1.5M"
 */
export function fmtCurrencyCompact(value: number, currency = "USD", locale = "en-US"): string {
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  const sym = new Intl.NumberFormat(locale, { style: "currency", currency, maximumFractionDigits: 0 })
    .formatToParts(0)
    .find((p) => p.type === "currency")?.value ?? "$";

  if (abs >= 1e12) return `${sign}${sym}${(abs / 1e12).toFixed(2)}T`;
  if (abs >= 1e9)  return `${sign}${sym}${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6)  return `${sign}${sym}${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 1e3)  return `${sign}${sym}${(abs / 1e3).toFixed(1)}K`;
  return `${sign}${sym}${abs.toFixed(0)}`;
}

/** Format a percentage. Always uses ± sign for non-zero.
 *  fmtPct(0.0325) → "+3.3%"
 *  fmtPct(-0.12, 1) → "-12.0%"
 */
export function fmtPct(value: number, decimals = 1): string {
  const pct = value * (Math.abs(value) < 1 ? 100 : 1); // handle both 0.03 and 3.0
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(decimals)}%`;
}

/** Format a plain number with locale grouping.
 *  fmtNumber(1234567, "de-DE") → "1.234.567"
 */
export function fmtNumber(value: number, locale = "en-US", decimals = 0): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: decimals }).format(value);
}

/** Locale-aware full date: "Apr 3, 2026" / "3 Apr 2026" */
export function fmtDate(date: Date | string, locale = "en-US"): string {
  const d = typeof date === "string" ? new Date(date) : date;
  return new Intl.DateTimeFormat(locale, { month: "short", day: "numeric", year: "numeric" }).format(d);
}

/** Short date for chart axes: "4/3" (en-US) / "03/04" (en-GB) */
export function fmtDateShort(date: Date | string, locale = "en-US"): string {
  const d = typeof date === "string" ? new Date(date) : date;
  return new Intl.DateTimeFormat(locale, { month: "numeric", day: "numeric" }).format(d);
}

/** Date + time: "Apr 5, 2026, 2:30 PM" */
export function fmtDateTime(date: Date | string, locale = "en-US"): string {
  const d = typeof date === "string" ? new Date(date) : date;
  return new Intl.DateTimeFormat(locale, {
    month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit",
  }).format(d);
}
