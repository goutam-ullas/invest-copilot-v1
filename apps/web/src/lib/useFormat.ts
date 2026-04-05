import { useMemo } from "react";
import { useAuth } from "@/providers/AuthProvider";
import { fmtCurrency, fmtCurrencyCompact, fmtDate, fmtDateShort, fmtDateTime, fmtPct, fmtNumber } from "./format";

/**
 * Hook that returns formatter functions bound to the current user's locale and currency.
 *
 * Usage:
 *   const { fmtC, fmtCC, fmtD, fmtDS, fmtP, fmtN } = useFormat();
 *   <span>{fmtC(1234.56)}</span>         // "$1,234.56" or "£1,234.56"
 *   <span>{fmtCC(1_500_000)}</span>      // "$1.5M" or "£1.5M"
 *   <span>{fmtC(42.50, "GBP")}</span>   // always "£42.50" (override currency for stock prices)
 */
export function useFormat() {
  const { displayCurrency, locale } = useAuth();

  return useMemo(() => ({
    /** Full currency: user's display currency by default, override for stock-native prices */
    fmtC: (value: number, currency?: string, opts?: { maximumFractionDigits?: number; minimumFractionDigits?: number }) =>
      fmtCurrency(value, currency ?? displayCurrency, locale, opts),
    /** Compact currency ($1.2M) */
    fmtCC: (value: number, currency?: string) =>
      fmtCurrencyCompact(value, currency ?? displayCurrency, locale),
    /** Full date */
    fmtD: (date: Date | string) => fmtDate(date, locale),
    /** Short date (chart axis) */
    fmtDS: (date: Date | string) => fmtDateShort(date, locale),
    /** Date + time */
    fmtDT: (date: Date | string) => fmtDateTime(date, locale),
    /** Percentage */
    fmtP: fmtPct,
    /** Plain number */
    fmtN: (value: number, decimals?: number) => fmtNumber(value, locale, decimals),
    /** Raw values for conditional use */
    displayCurrency,
    locale,
  }), [displayCurrency, locale]);
}
