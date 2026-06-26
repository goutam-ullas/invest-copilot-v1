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

/**
 * Three-tier conviction label used by card surfaces where we show the
 * tier name only (no numeric score, which is meaningless to users
 * without a known scale). 70+ HIGH / 40+ MEDIUM / else LOW.
 */
export function convictionTier(pct: number | null | undefined): "HIGH" | "MEDIUM" | "LOW" | null {
  if (pct == null || !Number.isFinite(pct)) return null;
  if (pct >= 70) return "HIGH";
  if (pct >= 40) return "MEDIUM";
  return "LOW";
}

/** Conviction color from percentage. */
export function convictionColor(pct: number): string {
  if (pct >= 60) return "var(--tone-good)";
  if (pct >= 40) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

/**
 * Map `sell_side_ratings.consensus_rating` (1.0–5.0 scale, Finnhub
 * convention where higher = more bullish) to the human-readable
 * bucket label used across surfaces:
 *   5.0 unanimous strong buy ←→ 1.0 unanimous strong sell.
 */
export function streetRatingLabel(rating: number | null | undefined): string {
  if (rating == null) return "—";
  if (rating >= 4.5) return "Strong Buy";
  if (rating >= 3.5) return "Buy";
  if (rating >= 2.5) return "Hold";
  if (rating >= 1.5) return "Sell";
  return "Strong Sell";
}

/**
 * View label mapping (de-adviced 2026-06-26):
 *   POSITIVE → Positive
 *   NEGATIVE → Negative
 *   NEUTRAL  → Neutral
 * The Lead Analyst emits POSITIVE/NEUTRAL/NEGATIVE valuation
 * assessments. These render as Dawo's *read* of the name — research
 * output, never a personalized buy/sell call. The prior
 * UNDERVALUED/OVERVALUED wording whispered a trade instruction next to
 * the conviction bar; the bare directional word (paired with its
 * "View"/"Dawo" context label at the render site) keeps it an
 * assessment.
 */
export function viewLabel(view: string): string {
  const v = (view || "").toUpperCase();
  if (v === "POSITIVE") return "Positive";
  if (v === "NEGATIVE") return "Negative";
  if (v === "NEUTRAL" || v === "") return "Neutral";
  return v;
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
  /**
   * Phase 7.33 — split-adjusted cost basis and P&L.
   * `avg_cost_adj` is present when the backend had a confirmed
   * `purchase_date` AND splits were applied after that date. When
   * null, the UI falls back to raw `avg_cost` and may render a
   * "looks pre-split" opt-in badge (see avg_cost_looks_presplit).
   * `avg_cost` itself is always the raw user-entered value (never
   * mutated) so the tooltip can show "Adjusted from $850".
   */
  avg_cost_adj: number | null;
  splits_applied: Array<{ ex_date: string; numerator: number; denominator: number }> | null;
  avg_cost_looks_presplit: boolean | null;
  candidate_splits: Array<{ ex_date: string; numerator: number; denominator: number }> | null;
  /**
   * Raw (un-adjusted) P&L kept alongside the adjusted numbers so a
   * debug toggle or audit view can show the before/after.
   */
  unrealized_pnl_raw: number | null;
  unrealized_pnl_pct_raw: number | null;
  /** Optional: the lot-opening date when backend has it. ISO YYYY-MM-DD. */
  purchase_date: string | null;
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
  const b = (v: any): boolean | null =>
    typeof v === "boolean" ? v : v === 1 ? true : v === 0 ? false : null;
  const splitArr = (v: any): HoldingSnapshot["splits_applied"] => {
    if (!Array.isArray(v)) return null;
    const out: NonNullable<HoldingSnapshot["splits_applied"]> = [];
    for (const item of v) {
      if (!item || typeof item !== "object") continue;
      const ex = typeof item.ex_date === "string" ? item.ex_date : null;
      const num = Number(item.numerator);
      const den = Number(item.denominator);
      if (ex && Number.isFinite(num) && Number.isFinite(den) && num > 0 && den > 0) {
        out.push({ ex_date: ex, numerator: num, denominator: den });
      }
    }
    return out.length > 0 ? out : null;
  };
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
    avg_cost_adj: n(raw.avg_cost_adj),
    splits_applied: splitArr(raw.splits_applied),
    avg_cost_looks_presplit: b(raw.avg_cost_looks_presplit),
    candidate_splits: splitArr(raw.candidate_splits),
    unrealized_pnl_raw: n(raw.unrealized_pnl_raw),
    unrealized_pnl_pct_raw: n(raw.unrealized_pnl_pct_raw),
    purchase_date: s(raw.purchase_date),
  };
}
