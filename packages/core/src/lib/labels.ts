/**
 * Analytical labels for portfolio intelligence.
 *
 * View path (analyst valuation assessment — research output, all tiers):
 *   POSITIVE   →  "Model above"
 *   NEUTRAL    →  "Near model"
 *   NEGATIVE   →  "Model below"
 *
 * Action path (strategy trades — Advisor-tier surfaces only):
 *   BUY / BUY MORE / ADD →  "Buy"
 *   TRIM / SELL          →  "Sell"
 *   HOLD                 →  "Hold"
 *   BUY NEW              →  "Opportunity"
 *   SWAP                 →  "Alternative"
 *
 * 2026-05-18 (Path C) — the view path emits research vocabulary
 * (Model above/Near model/Model below) so the analyst surfaces
 * read as model-gap research instead of personalized buy/sell calls. The
 * Lead Analyst already produces POSITIVE/NEUTRAL/NEGATIVE valuation
 * assessments; this restores parity with the underlying model. Action
 * verbs remain on the action path, which only renders inside
 * Advisor-tier surfaces.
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

  // View-based (from analyst rankings — valuation assessment, research)
  if (v === "POSITIVE") return "Model above";
  if (v === "NEGATIVE") return "Model below";
  if (v === "NEUTRAL") return "Near model";

  return "";
}

export function analyticalClass(label: string): string {
  switch (label) {
    case "Buy":
    case "Opportunity":
    case "Model above":
      return "verdictPositive";
    case "Sell":
    case "Model below":
      return "verdictNegative";
    case "Hold":
    case "Near model":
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
