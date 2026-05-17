/**
 * Analytical labels for portfolio intelligence.
 *
 * Regulatory framing: we provide data-driven analysis, not investment advice.
 * Labels describe what the data shows, not what the user should do.
 *
 * Internal (backend)  →  User-facing (frontend)
 * POSITIVE / BUY       →  "Undervalued"
 * NEGATIVE / SELL      →  "Overvalued"
 * NEUTRAL / HOLD       →  "Fair value"
 * TRIM                 →  "Overvalued"
 * BUY MORE / ADD MORE  →  "Undervalued"
 * BUY NEW              →  "Opportunity"
 * SWAP                 →  "Alternative"
 *
 * 2026-05-17 — was mapping BUY/BUY MORE/ADD MORE/ADD to "Underweight",
 * which collides with the Wall Street meaning (Underweight = SELL in
 * analyst ratings). Switched to "Undervalued" so the label matches the
 * view-based path.
 */

export function analyticalLabel(
  action: string | undefined | null,
  view?: string | undefined | null
): string {
  const a = (action || "").toUpperCase();
  const v = (view || "").toUpperCase();

  // Action-based (from strategy trades)
  if (a === "TRIM" || a === "SELL") return "Overvalued";
  if (a === "BUY" || a === "BUY MORE" || a === "ADD MORE" || a === "ADD") return "Undervalued";
  if (a === "BUY NEW") return "Opportunity";
  if (a === "SWAP") return "Alternative";
  if (a === "HOLD") return "Fair value";

  // View-based (from analyst rankings)
  if (v === "POSITIVE") return "Undervalued";
  if (v === "NEGATIVE") return "Overvalued";
  if (v === "NEUTRAL") return "Fair value";

  return "";
}

export function analyticalClass(label: string): string {
  switch (label) {
    case "Undervalued":
    case "Opportunity":
      return "verdictPositive";
    case "Overvalued":
      return "verdictNegative";
    case "Fair value":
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
