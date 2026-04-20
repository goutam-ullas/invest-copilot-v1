/**
 * labelFormat — Phase 7.7f shared formatters for the symbol deep-dive.
 *
 * Backend serializes business-model classifications, primary value
 * drivers, method names, and assumption keys as snake_case enum values
 * (e.g. `platform_network_effects`, `mobility_gross_bookings_growth`).
 * Multiple frontend surfaces render these — they should all prettify
 * the same way.
 *
 * Exports:
 *   - prettifyEnum(raw): snake_case → Title case sentence
 *   - BUSINESS_MODEL_GLOSS: 1-line plain-English explanation for each
 *     known business_model classification from the Lead Analyst prompt.
 *     Unknown values fall through with `prettifyEnum` only.
 */

/** Turn `platform_network_effects` into `Platform network effects`. */
export function prettifyEnum(raw: string): string {
  if (!raw) return "";
  return raw
    .replace(/_/g, " ")
    .toLowerCase()
    .replace(/^./, (c) => c.toUpperCase());
}

/**
 * Plain-English subtitle for each business_model classification the
 * understand_symbol tool emits. Keep these to ≤110 chars — they render
 * inline under the pill, not a tooltip.
 */
export const BUSINESS_MODEL_GLOSS: Record<string, string> = {
  platform_network_effects:
    "Value compounds as more users + suppliers + merchants join — network effects are the moat.",
  hypergrowth_consumer:
    "Top-line growth dominates; margin expansion is a secondary story that plays out years later.",
  moated_cashflow_compounder:
    "Durable competitive advantage plus consistent FCF — valuation hinges on ROIC stability.",
  commodity_cyclical:
    "Revenue and margin swing with the underlying commodity cycle; timing matters as much as quality.",
  regulated_utility:
    "Returns capped by regulator-allowed rate of return; growth tied to rate-base expansion.",
  enterprise_saas:
    "Recurring subscription revenue, high gross margins, value driven by net retention + land-and-expand.",
  biotech_pipeline:
    "Value hinges on binary regulatory/clinical outcomes; cash-flow profile lumpy until approval.",
  capital_intensive_industrial:
    "ROIC vs cost of capital is the game; margin stability + reinvestment runway matter most.",
  financial_intermediary:
    "Earnings driven by spread income + credit losses; regulated capital ratios cap operating leverage.",
  luxury_discretionary:
    "Brand strength + pricing power are the moat; cyclical to discretionary spend but less than mass-market.",
};

/** Look up gloss; falls through to null (caller decides whether to render). */
export function businessModelGloss(raw: string | null | undefined): string | null {
  if (!raw) return null;
  return BUSINESS_MODEL_GLOSS[raw] ?? null;
}

/**
 * Canonical price formatter used across the symbol deep-dive. Policy
 * is "more precision at lower prices":
 *   - < $1        → 3 decimals ($0.457)
 *   - < $100      → 2 decimals ($49.18)
 *   - $100-$9999  → 0 decimals ($1,234)
 *   - ≥ $10,000   → 0 decimals with thousands separator ($12,345)
 * Returns "—" for null / undefined / non-finite input.
 */
export function fmtPrice(p: number | null | undefined): string {
  if (typeof p !== "number" || !Number.isFinite(p)) return "—";
  if (Math.abs(p) < 1) return `$${p.toFixed(3)}`;
  if (Math.abs(p) < 100) return `$${p.toFixed(2)}`;
  return `$${Math.round(p).toLocaleString("en-US")}`;
}
