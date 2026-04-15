/**
 * Shared signal formatting, sentiment detection, and color utilities.
 * Used by StockResearchCardV2, HoldingDetailV2, OpportunityCard, etc.
 */

// ── Keyword lists for sentiment detection ────────────────────────────────────

const POSITIVE_KEYWORDS = [
  "strong", "healthy", "growing", "positive", "improving", "stable",
  "good", "clean", "raised", "bullish", "high", "expanding", "solid",
  "robust", "favorable",
];

const NEGATIVE_KEYWORDS = [
  "weak", "declining", "negative", "deteriorating", "poor", "flag",
  "lowered", "bearish", "low", "shrinking", "concern", "risk",
  "warning", "stressed", "risky",
];

// ── Signal formatting ────────────────────────────────────────────────────────

/** Format any signal value to a display string. */
export function formatSignalValue(val: any): string {
  if (val === null || val === undefined) return "\u2014";
  if (typeof val === "number") return val.toFixed(2);
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "string") return val;
  if (typeof val === "object") {
    if ("value" in val) return formatSignalValue(val.value);
    if ("score" in val) return formatSignalValue(val.score);
    if ("label" in val) return String(val.label);
    const keys = Object.keys(val);
    if (keys.length === 0) return "\u2014";
    return `${keys[0]}: ${formatSignalValue(val[keys[0]])}`;
  }
  return String(val);
}

// ── Sentiment detection ──────────────────────────────────────────────────────

/** Determine signal sentiment: true=good, false=bad, null=neutral */
export function getSignalSentiment(val: any): boolean | null {
  if (val === null || val === undefined) return null;
  // Object with explicit positive field (from API)
  if (typeof val === "object" && "positive" in val) return val.positive;
  // Boolean
  if (typeof val === "boolean") return val;
  // String keyword matching
  const text = (
    typeof val === "string"
      ? val
      : typeof val === "object" && "value" in val
        ? String(val.value)
        : typeof val === "object" && "label" in val
          ? String(val.label)
          : formatSignalValue(val)
  ).toLowerCase();
  if (POSITIVE_KEYWORDS.some(w => text.includes(w))) return true;
  if (NEGATIVE_KEYWORDS.some(w => text.includes(w))) return false;
  return null;
}

/**
 * Full signal label extraction — returns display text + sentiment.
 * Handles strings, objects with positive field, objects with label/value.
 */
export function signalLabel(v: any): { text: string; positive: boolean | null } {
  if (v == null) return { text: "\u2014", positive: null };
  // Object with explicit positive field from API
  if (typeof v === "object" && "positive" in v) {
    const text = String(v.value || v.label || v.score || "\u2014");
    return { text, positive: v.positive };
  }
  if (typeof v === "string") {
    if (v === "unknown") return { text: "Insufficient data", positive: null };
    const lc = v.toLowerCase();
    const pos = POSITIVE_KEYWORDS.some(w => lc.includes(w));
    const neg = NEGATIVE_KEYWORDS.some(w => lc.includes(w));
    return { text: v, positive: pos ? true : neg ? false : null };
  }
  if (typeof v === "object") {
    const label = String(v.label || v.value || "unknown");
    if (label === "unknown") return { text: "Insufficient data", positive: null };
    const lc = label.toLowerCase();
    const pos = POSITIVE_KEYWORDS.some(w => lc.includes(w));
    const neg = NEGATIVE_KEYWORDS.some(w => lc.includes(w));
    return { text: label, positive: pos ? true : neg ? false : null };
  }
  return { text: String(v), positive: null };
}

// ── Color utilities ──────────────────────────────────────────────────────────

/** CSS color for a signal value based on its sentiment. */
export function signalColor(val: any): string {
  const s = getSignalSentiment(val);
  if (s === true) return "var(--tone-good)";
  if (s === false) return "var(--tone-bad)";
  return "var(--tone-warn)";
}

/** CSS color for a numeric score (0-100). */
export function scoreColor(score: number | null | undefined): string {
  if (score == null) return "var(--muted)";
  if (score >= 70) return "var(--tone-good)";
  if (score >= 50) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

/** Conviction label from percentage. */
export function convictionLabel(pct: number): string {
  if (pct >= 75) return "Very High";
  if (pct >= 60) return "High";
  if (pct >= 40) return "Moderate";
  return "Low";
}

/** Conviction color from percentage. */
export function convictionColor(pct: number): string {
  if (pct >= 60) return "var(--tone-good)";
  if (pct >= 40) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

/** View label mapping: POSITIVE→BUY, NEGATIVE→SELL, else as-is or HOLD. */
export function viewLabel(view: string): string {
  const v = (view || "").toUpperCase();
  return v === "POSITIVE" ? "BUY" : v === "NEGATIVE" ? "SELL" : v || "HOLD";
}

/** View color based on view string. */
export function viewColor(view: string): string {
  const v = (view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad)";
  return "var(--accent)";
}

/** Format market cap to human-readable string. */
export function fmtMktCap(v: number | null | undefined, cc?: (n: number) => string): string {
  if (!v || v <= 0) return "\u2014";
  if (cc) return cc(v);
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}

// ── Signal display labels ────────────────────────────────────────────────────

export const SIGNAL_LABELS: Record<string, string> = {
  balance_sheet: "Balance Sheet",
  revenue_trend: "Revenue Trend",
  profitability_fcf: "Profitability / FCF",
  earnings_accrual_signal: "Earnings Quality",
  interest_coverage_signal: "Interest Coverage",
  guidance_outlook: "Guidance Outlook",
  guidance_signal: "Guidance Outlook",
  momentum_signal: "Momentum",
  price_momentum_signal: "Price Momentum",
  sector_momentum_signal: "Sector Momentum",
  growth: "Growth",
  margins: "Margins",
  leverage: "Leverage",
};

/** Get a human-readable label for a signal key. */
export function getSignalDisplayLabel(key: string): string {
  return SIGNAL_LABELS[key] || key.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

// ── Holding snapshot coercion ────────────────────────────────────────────────

/**
 * Normalized shape for a user-held position, safe to hand to render code.
 * Every numeric field is either a finite number or null — no strings, no NaN.
 */
export type HoldingSnapshot = {
  qty: number | null;
  avg_cost: number | null;
  mkt_price: number | null;
  price: number | null;
  mkt_value: number | null;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  weight_pct: number | null;
  day_change_pct: number | null;
  company_name: string | null;
  sector: string | null;
};

/**
 * Coerce an arbitrary holding-data payload into a HoldingSnapshot.
 * Strings that parse as numbers become numbers; NaN/undefined/non-numeric
 * become null. Returns null for non-objects or falsy input.
 *
 * Call this once at the boundary (e.g. SymbolCard entry) so render code
 * never has to guard against string-valued numeric fields.
 */
export function normalizeHolding(raw: any): HoldingSnapshot | null {
  if (!raw || typeof raw !== "object") return null;
  const n = (v: any): number | null => {
    if (v === null || v === undefined || v === "") return null;
    const x = Number(v);
    return Number.isFinite(x) ? x : null;
  };
  const s = (v: any): string | null => (typeof v === "string" && v.length > 0 ? v : null);
  const mkt_price = n(raw.mkt_price);
  return {
    qty: n(raw.qty),
    avg_cost: n(raw.avg_cost),
    mkt_price,
    price: n(raw.price) ?? mkt_price,
    mkt_value: n(raw.mkt_value),
    unrealized_pnl: n(raw.unrealized_pnl),
    unrealized_pnl_pct: n(raw.unrealized_pnl_pct),
    weight_pct: n(raw.current_weight) ?? n(raw.weight_pct),
    day_change_pct: n(raw.day_change_pct),
    company_name: s(raw.company_name),
    sector: s(raw.sector),
  };
}
