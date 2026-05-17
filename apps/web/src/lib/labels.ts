/**
 * Analytical labels for portfolio intelligence.
 *
 * Internal (backend)  →  User-facing (frontend)
 * POSITIVE / BUY       →  "Buy"
 * NEGATIVE / SELL      →  "Sell"
 * NEUTRAL / HOLD       →  "Hold"
 * TRIM                 →  "Sell"
 * BUY MORE / ADD MORE  →  "Buy"
 * BUY NEW              →  "Opportunity"
 * SWAP                 →  "Alternative"
 *
 * 2026-05-17 — unified terminology across holdings table + per-symbol
 * view. Was emitting "Undervalued / Overvalued / Fair value" here while
 * the per-symbol hero badges showed raw "POSITIVE / NEGATIVE / NEUTRAL"
 * — same data, two vocabularies. Both surfaces now use Buy / Sell /
 * Hold; the per-symbol viewTone helpers were aligned in parallel.
 */

export function analyticalLabel(
  action: string | undefined | null,
  view?: string | undefined | null
): string {
  const a = (action || "").toUpperCase();
  const v = (view || "").toUpperCase();

  // Action-based (from strategy trades)
  if (a === "TRIM" || a === "SELL") return "Sell";
  if (a === "BUY" || a === "BUY MORE" || a === "ADD MORE" || a === "ADD") return "Buy";
  if (a === "BUY NEW") return "Opportunity";
  if (a === "SWAP") return "Alternative";
  if (a === "HOLD") return "Hold";

  // View-based (from analyst rankings)
  if (v === "POSITIVE") return "Buy";
  if (v === "NEGATIVE") return "Sell";
  if (v === "NEUTRAL") return "Hold";

  return "";
}

export function analyticalClass(label: string): string {
  switch (label) {
    case "Buy":
    case "Opportunity":
      return "verdictPositive";
    case "Sell":
      return "verdictNegative";
    case "Hold":
      return "verdictNeutral";
    case "Alternative":
      return "verdictAlternative";
    default:
      return "verdictNA";
  }
}

export function convictionLabel(conviction: number | undefined | null): string {
  if (conviction == null || conviction <= 0) return "";
  if (conviction >= 75) return "Strong";
  if (conviction >= 55) return "Moderate";
  return "Low";
}

export function tradeActionLabel(action: string): string {
  const a = (action || "").toUpperCase();
  if (a === "TRIM") return "REDUCE";
  if (a === "BUY NEW") return "NEW";
  if (a === "BUY MORE" || a === "ADD MORE" || a === "ADD") return "ADD";
  if (a === "SWAP") return "SWAP";
  return a;
}
