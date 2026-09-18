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
 *  fmtCurrencyCompact(279_022_700_000) → "$279.0B"  (Phase 7.34 — was the
 *      missing tier that made AnalysisTerminal render "$279022.7M").
 *  fmtCurrencyCompact(875.5) → "$876"  (small values: rounded, grouped).
 *  fmtCurrencyCompact(12_500_000_000_000) → "$12.50T"  (trillions for
 *      the rare global-cap aggregate display).
 *
 * Grouping (commas) is applied to the < 1K branch so a raw dollar amount
 * like 9,876 reads "$9,876" not "$9876". Compact tiers above 1K already
 * have at most 1–2 digits before the suffix so grouping there is moot.
 */
export function fmtCurrencyCompact(value: number, currency = "USD", locale = "en-US"): string {
  const v = Number.isFinite(value) ? value : 0;
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  const sym = new Intl.NumberFormat(locale, { style: "currency", currency, maximumFractionDigits: 0 })
    .formatToParts(0)
    .find((p) => p.type === "currency")?.value ?? "$";

  if (abs >= 1e12) return `${sign}${sym}${(abs / 1e12).toFixed(2)}T`;
  if (abs >= 1e9)  return `${sign}${sym}${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6)  return `${sign}${sym}${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 1e3)  return `${sign}${sym}${(abs / 1e3).toFixed(1)}K`;
  // Apply locale grouping in the < 1K branch so $9,876 doesn't render as
  // a bare "$9876". Round to 0 decimals to stay compact.
  return `${sign}${sym}${new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(abs)}`;
}

/** Format a percentage. Always uses ± sign for non-zero.
 *  fmtPct(0.0325) → "+3.3%"
 *  fmtPct(-0.12, 1) → "-12.0%"
 *
 * Phase 7.48 (C2) — when |pct| < 0.1 (i.e. would round to "0.0%" at 1
 * decimal) but the value is non-zero, automatically bump to 2 decimals
 * so a meaningful loss like −$98M on a $276B portfolio shows as
 * "-0.04%" instead of misleadingly reading as "-0.0%".
 */
export function fmtPct(value: number, decimals = 1): string {
  const pct = value * (Math.abs(value) < 1 ? 100 : 1); // handle both 0.03 and 3.0
  const useDecimals =
    pct !== 0 && Math.abs(pct) < 0.1 ? Math.max(decimals, 2) : decimals;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(useDecimals)}%`;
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


// ── Verdict-lens helpers (shared by web + mobile) ───────────────────────────

export type VerdictTone = "good" | "warn" | "bad";

export function viewTone(view?: string | null): { tone: VerdictTone; label: string } {
  const v = (view ?? "").toUpperCase();
  if (v === "POSITIVE") return { tone: "good", label: "Model above" };
  if (v === "NEGATIVE") return { tone: "bad", label: "Model below" };
  return { tone: "warn", label: "Near model" };
}

export function pnlTone(v?: number | null): VerdictTone {
  if (typeof v !== "number") return "warn";
  return v >= 0 ? "good" : "bad";
}

/** Compact money: $1.2K / $3.4M / $12 / $4.56 (sub-$10 keeps cents). */
export function money(v?: number | null): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1_000_000_000) return `$${(v / 1_000_000_000).toFixed(1)}B`;
  if (a >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (a >= 10_000) return `$${(v / 1_000).toFixed(1)}K`;
  if (a >= 10) return `$${v.toFixed(0)}`;
  return `$${v.toFixed(2)}`;
}

/** Signed percent from a RATIO (0.12 → +12%). */
export function pctRatio(v?: number | null, decimals = 0): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  const p = v * 100;
  return `${p >= 0 ? "+" : ""}${p.toFixed(decimals)}%`;
}

/** Signed percent from an ALREADY-PERCENT value (12 → +12%). */
export function pctValue(v?: number | null, decimals = 0): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(decimals)}%`;
}

// ── Phase 7.34 — single source of truth for concentration & sector labels ──

export type ConcentrationTone = "good" | "amber" | "red";

/**
 * Canonical retail-portfolio HHI bands. Phase 7.35 recalibration —
 * the original Phase 7.34 ladder of 1500/2500 was inherited from
 * DOJ/FTC merger guidelines (a different domain) and labelled
 * Berkshire Hathaway (HHI ≈ 1185, top 5 ≈ 60% of capital) as
 * "low / well-diversified", which contradicts every investor's
 * intuition. New ladder is calibrated to retail expectation.
 *
 *   < 1000        → low       / "good"  (S&P 500 ≈ 60; broad funds)
 *   1000..1999    → moderate  / "amber" (Berkshire 1185 lands here)
 *   2000..2999    → high      / "red"   (equal-weight 5 stocks ≈ 2000)
 *   ≥ 3000        → very high / "red"   (one ~50% holding ≈ 2500+)
 *
 * Single source of truth — every render site (Portfolio Health card,
 * Analysis overview prose, Effective Concentration cards, Strategy
 * diagnosis, Holdings key facts, ConcentrationInline gauge,
 * PortfolioSummaryCard chat artifact) calls this helper.
 *
 * Tone collapses "high" and "very high" into red so the existing
 * 3-tone color contract stays intact; the label string differs.
 */
export function concentrationLabel(hhi: number | null | undefined): {
  label: string;
  tone: ConcentrationTone;
} {
  if (typeof hhi !== "number" || !Number.isFinite(hhi) || hhi <= 0) {
    return { label: "—", tone: "good" };
  }
  if (hhi >= 3000) return { label: "very high", tone: "red" };
  if (hhi >= 2000) return { label: "high", tone: "red" };
  if (hhi >= 1000) return { label: "moderate", tone: "amber" };
  return { label: "low", tone: "good" };
}

/**
 * Sector-coverage helper. Backend xray emits a `sector_weights` array that
 * may include an "Unknown" bucket plus a `missing_sectors` array that
 * already excludes Unknown from the GICS-11 reference set. Three different
 * UI surfaces previously computed the count three different ways
 * (PortfolioScreen used `11 - missing.length` correctly; AnalysisTerminal
 * counted `sector_weights.length` and inflated by Unknown). This helper
 * returns one canonical answer.
 */
export function sectorCount(xray: {
  sector_weights?: Array<{ sector?: string | null; weight?: number | null }> | null;
  missing_sectors?: string[] | null;
} | null | undefined): {
  present: number;
  total: number;
  missing: string[];
} {
  const TOTAL = 11; // GICS standard sector set
  if (!xray) return { present: 0, total: TOTAL, missing: [] };
  const missing = Array.isArray(xray.missing_sectors)
    ? xray.missing_sectors.filter((s): s is string => typeof s === "string" && s.length > 0 && s !== "Unknown")
    : [];
  // Prefer 11 − missing.length when missing is present (server-side truth).
  // Fall back to filtered array length when missing is absent (legacy rows).
  if (missing.length > 0 || (Array.isArray(xray.sector_weights) && xray.sector_weights.length > 0)) {
    if (Array.isArray(xray.missing_sectors)) {
      return { present: TOTAL - missing.length, total: TOTAL, missing };
    }
    const present = (xray.sector_weights ?? []).filter(
      (s) => s && typeof s.sector === "string" && s.sector !== "Unknown",
    ).length;
    return { present, total: TOTAL, missing };
  }
  return { present: 0, total: TOTAL, missing: [] };
}

/**
 * Map an internal citation `kind` enum to a public-facing label. The
 * narrative composer emits values like `filing_bull`, `scenario_base`,
 * `earnings_call` — those are internal vocabulary that should never
 * surface to end users as "filing bull" or "scenario base".
 *
 * Used by CitedProse + CoverageFooter to render citation pills.
 * Falls through to "Source" for unknown / future kinds rather than
 * leaking the raw enum.
 */
export function kindLabel(kind: string | null | undefined): string {
  if (!kind || typeof kind !== "string") return "Source";
  const k = kind.toLowerCase().trim();
  if (k === "filing_bull" || k === "filing_bear" || k.startsWith("filing")) return "SEC filing";
  if (k === "earnings_call" || k === "transcript") return "Earnings call";
  if (k === "sell_side_consensus" || k === "consensus") return "Analyst consensus";
  if (k === "segment_filing" || k === "segments") return "10-K segment data";
  if (k.startsWith("scenario")) return "Internal scenario";
  if (k === "tornado" || k === "stress") return "Stress test";
  if (k === "peer_regression" || k === "peer") return "Peer regression";
  if (k === "web" || k === "web_search") return "Web source";
  return "Source";
}

/**
 * Map a `source_tier` enum from the evidence registry (source_registry.py)
 * to a plain-English phrase. The raw values ("thin_paid", "primary_public",
 * "fallback_public") leak implementation vocabulary if rendered with a
 * naive underscore-replace, so this gives readers a human phrase instead.
 *
 * Used by the CitationPill tooltips on ScenarioCard + the page-level
 * SourcesIndependencePanel. Unknown / future tiers fall through to a
 * capitalized-words rendering rather than the raw enum.
 */
export function humanizeSourceTier(tier: string | null | undefined): string {
  if (!tier || typeof tier !== "string") return "";
  const t = tier.toLowerCase().trim();
  if (t === "primary_public") return "primary public source";
  if (t === "thin_paid") return "limited paid coverage";
  if (t === "rich_paid") return "well-covered paid source";
  if (t === "fallback_public") return "secondary public source";
  if (t === "internal_model" || t === "model") return "Dawo model output";
  // Unknown / future tier — humanize the enum (capitalize, drop underscores)
  // so we never leak a raw "snake_case" token to the reader.
  return t.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Turn an advisory numeric-consistency flag string (scenario_consistency.py)
 * into a plain-English sentence. The backend emits terse, technical flag
 * strings (e.g. "method_dispersion_high", "consensus_pt_divergent"); this
 * renders them as something a non-analyst can act on. Unknown flags fall
 * through to a sentence-cased version of the raw string — nothing is hidden.
 */
export function humanizeConsistencyFlag(flag: string | null | undefined): string {
  if (!flag || typeof flag !== "string") return "";
  const f = flag.toLowerCase();
  if (f.includes("dispersion")) {
    return "The valuation methods disagree by a wide margin for this scenario — treat the blended price as a rough estimate.";
  }
  if (f.includes("consensus") || f.includes("sell_side") || f.includes("sell-side")) {
    return "This scenario's price sits well away from the sell-side analyst target — Dawo and the Street see this one differently.";
  }
  // Unknown flag — surface it sentence-cased rather than dropping it.
  const cleaned = flag.replace(/_/g, " ").trim();
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}
