/**
 * Shared DCF assumption-slider field definitions — used by both the base-case
 * AssumptionSliders (pure-DCF what-if) and the per-scenario
 * ScenarioAssumptionEditor (blend reassume). Single source of truth for the
 * slider ranges, formatting, glossary terms, and the plain-English caution
 * guardrails, so the two surfaces never drift.
 */
import type { GlossaryTerm } from "@/lib/glossary";

export type Caution = { level: "warn" | "bad"; msg: string };

export type SliderDef = {
  key: string;
  label: string;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  /** Override key sent to the recalc / blend backend. */
  paramKey: string;
  /** Glossary term for the (?) tooltip, if one exists. */
  term?: GlossaryTerm;
  /** Sane band guardrail — flags assumptions that produce confident-looking
   *  but nonsensical prices. `all` carries the other slider values for
   *  cross-field checks (e.g. terminal growth vs WACC). */
  caution: (v: number, all: Record<string, number>) => Caution | null;
};

export const SLIDERS: SliderDef[] = [
  {
    key: "growth", label: "Company Rev CAGR", min: -0.10, max: 0.40, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "revenue_growth_cagr",
    caution: (v) =>
      v > 0.25 ? { level: "warn", msg: "Few companies sustain >25% revenue growth for 5 straight years." }
      : v < 0 ? { level: "warn", msg: "You're modeling a shrinking business — negative growth." }
      : null,
  },
  {
    key: "margin", label: "EBITDA Margin Y5", min: 0.05, max: 0.60, step: 0.01,
    format: (v) => `${(v * 100).toFixed(0)}%`, paramKey: "margin_y5", term: "ebitda_margin",
    caution: (v) =>
      v > 0.50 ? { level: "warn", msg: "Margins above 50% are rare outside asset-light software." } : null,
  },
  {
    key: "wacc", label: "WACC", min: 0.05, max: 0.18, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "wacc_override", term: "wacc",
    caution: (v) =>
      v < 0.06 ? { level: "warn", msg: "A discount rate below 6% is unusually low — it inflates fair value." }
      : v > 0.14 ? { level: "warn", msg: "A discount rate above 14% is very high — it depresses fair value." }
      : null,
  },
  {
    key: "tg", label: "Terminal Growth", min: 0, max: 0.05, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "terminal_growth", term: "terminal_growth",
    caution: (v, all) =>
      v >= (all.wacc ?? 0.09) ? { level: "bad", msg: "Terminal growth must stay below the discount rate, or the model breaks." }
      : v > 0.03 ? { level: "warn", msg: "Above ~3% implies the company outgrows the whole economy forever." }
      : null,
  },
  {
    key: "multiple", label: "Exit Multiple", min: 8, max: 35, step: 1,
    format: (v) => `${v.toFixed(0)}x`, paramKey: "exit_multiple", term: "exit_multiple",
    caution: (v) =>
      v > 30 ? { level: "warn", msg: "An exit multiple above 30× assumes a permanent premium." } : null,
  },
];

// ── Advanced (full-numeric) DCF inputs ──────────────────────────────────────
// Beyond the 5 primary drivers: structural inputs that Dawo normally reads from
// historicals/calibration. Surfaced under an "Advanced inputs" disclosure so the
// primary sliders stay legible. Keys match the backend override-key space
// (_OVERRIDE_KEYS in copilot_tools.py): tax_rate, capex_pct, nwc_pct (fractions,
// banded) + net_debt, diluted_shares (large absolutes, free numeric input).
export type AdvancedField = {
  key: string;                 // canonical override key
  label: string;
  kind: "slider" | "number";
  min?: number;
  max?: number;
  step?: number;
  format: (v: number) => string;     // display
  /** Parse a free-text number input back to the canonical value (number kind). */
  parse?: (s: string) => number | null;
  term?: GlossaryTerm;
};

const _fmtBillions = (v: number) => `$${(v / 1e9).toFixed(2)}B`;
const _fmtShares = (v: number) => `${(v / 1e9).toFixed(3)}B sh`;
const _parseBillions = (s: string) => {
  const x = Number(String(s).replace(/[^0-9.\-]/g, ""));
  return Number.isFinite(x) ? x * 1e9 : null;   // input is in $B
};
const _parseShares = (s: string) => {
  const x = Number(String(s).replace(/[^0-9.\-]/g, ""));
  return Number.isFinite(x) && x > 0 ? x * 1e9 : null;  // input is in B shares
};

export const ADVANCED_FIELDS: AdvancedField[] = [
  { key: "tax_rate", label: "Tax rate", kind: "slider", min: 0, max: 0.50, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%` },
  { key: "capex_pct", label: "Capex (% rev)", kind: "slider", min: 0, max: 0.40, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%` },
  { key: "nwc_pct", label: "ΔNWC (% rev)", kind: "slider", min: -0.10, max: 0.25, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%` },
  { key: "net_debt", label: "Net debt ($B)", kind: "number", format: _fmtBillions, parse: _parseBillions },
  { key: "diluted_shares", label: "Diluted shares (B)", kind: "number", format: _fmtShares, parse: _parseShares },
];


function num(v: unknown): number | null {
  if (v == null || v === "") return null;
  const x = typeof v === "number" ? v : Number(v);
  return Number.isFinite(x) ? x : null;
}

/** Seed the five slider values from a flat defaults bag (base-case path). */
export function computeInitial(defaults?: Record<string, number>): Record<string, number> {
  const d = defaults || {};
  return {
    growth: d.revenue_growth_cagr ?? d.growth_cagr ?? 0.10,
    margin: d.margin_y5 ?? 0.20,
    wacc: d.wacc ?? d.wacc_override ?? 0.09,
    tg: d.terminal_growth ?? 0.025,
    multiple: d.exit_multiple ?? d.forward_pe_multiple ?? 18,
  };
}

/** Seed the five slider values from a persisted per-scenario assumptions blob
 *  (handles the nested forward_pe.multiple + premium-vs-absolute WACC shapes). */
export function seedFromScenarioAssumptions(a: Record<string, any> | null | undefined): Record<string, number> {
  const x = a || {};
  return {
    growth: num(x.growth_cagr) ?? num(x.revenue_growth) ?? num(x.growth) ?? 0.10,
    margin: num(x.margin_y5) ?? num(x.ebitda_margin) ?? num(x.margin) ?? 0.20,
    // Absolute WACC is rarely persisted per scenario (only a risk premium), so
    // default to ~9%. Only matters as a display seed — the editor sends the
    // WACC override only if the user actually moves it.
    wacc: num(x.wacc) ?? 0.09,
    tg: num(x.terminal_growth) ?? 0.025,
    multiple: num(x.exit_multiple) ?? num(x.forward_pe?.multiple) ?? num(x.forward_pe_multiple) ?? 18,
  };
}

// ── XE UX Phase C2 — Expectations-Engine driver sliders (SEPARATE from the LA
// SLIDERS above; the engine models a different driver space and reprices via
// /engines/valuation/xe-reprice, not blendValuation). ABSOLUTE sliders. The
// backend bridge clamps every value to base-rate rails + Gordon caps and returns
// `clamped` reasons + `sigma_distance`; the caution here is a light client-side
// hint only (the bridge is authoritative). `paramKey` matches the engine driver
// keys the bridge expects. Ship-dark: only mounted under isXeBriefOn() + engine.
export const XE_SLIDERS: SliderDef[] = [
  {
    key: "growth_y1", label: "Company Growth Y1", min: -0.20, max: 0.60, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "growth_y1",
    caution: (v) =>
      v > 0.40 ? { level: "warn", msg: "Above ~40% near-term growth is rare and base rates fade it fast." }
      : v < -0.10 ? { level: "warn", msg: "You're modeling a sharp near-term contraction." }
      : null,
  },
  {
    key: "growth_2_5", label: "Company Growth Y2-5", min: -0.15, max: 0.45, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "growth_2_5",
    caution: (v) =>
      v > 0.25 ? { level: "warn", msg: "Few companies sustain >25% growth through years 2–5." }
      : null,
  },
  {
    key: "margin", label: "EBITDA Margin", min: 0.02, max: 0.55, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "margin", term: "ebitda_margin",
    caution: (v) =>
      v > 0.50 ? { level: "warn", msg: "Steady-state margins above 50% are rare outside asset-light software." } : null,
  },
  {
    key: "terminal", label: "Terminal growth", min: -0.02, max: 0.045, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "terminal", term: "terminal_growth",
    caution: (v) =>
      v > 0.03 ? { level: "warn", msg: "Above ~3% implies out-growing the whole economy forever — the engine caps this at the risk-free rate." }
      : null,
  },
  {
    key: "wacc", label: "Discount rate", min: 0.05, max: 0.20, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "wacc", term: "wacc",
    caution: (v) =>
      v < 0.06 ? { level: "warn", msg: "A discount rate below 6% is unusually low — it inflates fair value." }
      : v > 0.16 ? { level: "warn", msg: "Above 16% is very high — it heavily depresses fair value." }
      : null,
  },
];

/** Seed the XE driver sliders from the engine checklist's published posteriors
 *  (checklist.driver_posteriors). Missing drivers fall back to sane defaults; the
 *  engine caps terminal at the risk-free rate regardless of this seed. */
export function seedXeFromPosteriors(posteriors: Record<string, any> | null | undefined): Record<string, number> {
  const p = posteriors || {};
  const m = (k: string, d: number) => {
    const v = (p[k] && typeof p[k] === "object") ? num(p[k].mean) : null;
    return v ?? d;
  };
  return {
    growth_y1: m("growth_y1", 0.10),
    growth_2_5: m("growth_2_5", 0.08),
    margin: m("margin", 0.20),
    terminal: m("terminal", 0.025),
    // WACC isn't a posterior driver (it's a discount input) — default ~9%; only
    // sent when the user moves it.
    wacc: 0.09,
  };
}
