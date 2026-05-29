/**
 * scenarioFilters — pure helpers for the per-symbol Scenarios tab.
 *
 * 2026-05-15 — supports the IA redesign that consolidates scattered
 * bull/bear narrative + scenario assumptions + method prices + "what
 * would change this view" content into one walkthrough keyed by
 * scenario kind (bull / base / bear).
 *
 * Pure functions only — no React, no JSX. Easy to unit-test if/when
 * we want to.
 */

import type {
  ScenarioDetail,
  ScenarioAssumptions,
  PerScenarioMethodPriceMap,
} from "@/lib/symbolTypes";
import type { BullBearCase } from "../thesis/bullBearTypes";

export type ScenarioKind = "bull" | "base" | "bear";

/**
 * Filter a list of cases to a scenario kind using the most reliable
 * signal available:
 *
 *   1. The case's `category` field (e.g. "tailwind", "bull",
 *      "regulatory_tailwind", "headwind", "bear").
 *   2. The case's source: cases from bull_champion go bull-side, from
 *      adversarial_challenge go bear-side. This is handled UPSTREAM
 *      by the caller (it passes us bullCases vs bearCases). Here we
 *      take the union and split based on (1) — the union is needed
 *      because the user expects ALL supporting evidence for a
 *      scenario to live on that scenario's card, regardless of which
 *      analyst-pass produced it.
 *   3. When no category info is present, fall back to the assignment
 *      the caller gave us (bull → bull, bear → bear). Ambiguous cases
 *      with no category default to the kind we were originally given.
 *
 * The `base` kind is intentionally empty by default — base cases are
 * usually framed as the "Why this view holds today" content which
 * lives elsewhere (in thesis prose), not as discrete bullets.
 */
export function filterCasesToScenario(
  cases: BullBearCase[],
  originalKind: "bull" | "bear",
  filterToKind: ScenarioKind,
): BullBearCase[] {
  if (!Array.isArray(cases) || cases.length === 0) return [];
  if (filterToKind === "base") {
    // The "base" scenario rarely has discrete supporting cases — those
    // are framed as bullets which usually argue for upside or downside,
    // not for staying put. Show cases with a category like "neutral",
    // "base", or "structural" if any exist.
    return cases.filter((c) => {
      const cat = (c.category || "").toLowerCase();
      return cat.includes("neutral") || cat.includes("base") || cat.includes("structural");
    });
  }
  // bull or bear: prefer category match, fall back to the original kind.
  return cases.filter((c) => {
    const cat = (c.category || "").toLowerCase();
    if (filterToKind === "bull") {
      if (cat.includes("bull") || cat.includes("tailwind") || cat.includes("opportunity") ||
          cat.includes("upside") || cat.includes("reinforcement")) return true;
      if (cat.includes("bear") || cat.includes("headwind") || cat.includes("downside") ||
          cat.includes("rebuttal")) return false;
      // No category info — fall back to original assignment
      return originalKind === "bull";
    } else {
      // bear
      if (cat.includes("bear") || cat.includes("headwind") || cat.includes("downside") ||
          cat.includes("rebuttal") || cat.includes("risk")) return true;
      if (cat.includes("bull") || cat.includes("tailwind") || cat.includes("upside") ||
          cat.includes("reinforcement")) return false;
      return originalKind === "bear";
    }
  });
}

/**
 * Combine bull + bear case lists and split them by scenario kind. The
 * caller provides the original sources (which are imperfect signals);
 * we re-bucket using each case's `category` field where available.
 */
export function bucketCasesByScenario(
  bullCases: BullBearCase[],
  bearCases: BullBearCase[],
  baseCases: BullBearCase[] = [],
): Record<ScenarioKind, BullBearCase[]> {
  const fromBull = (bullCases || []).map((c) => ({ ...c, _origin: "bull" as const }));
  const fromBear = (bearCases || []).map((c) => ({ ...c, _origin: "bear" as const }));
  // Explicit LLM-authored base_cases — the structural supports for the
  // central case. These route to the base bucket directly (they don't
  // carry bull/bear categories, so the legacy category filter would have
  // dropped them).
  const fromBase = (baseCases || []).map((c) => ({ ...c, _origin: "base" as const }));
  const all = [...fromBull, ...fromBear, ...fromBase];

  return {
    bull: all
      .filter((c) => keepFor(c, "bull", c._origin))
      .map(stripOrigin),
    base: all
      .filter((c) => keepFor(c, "base", c._origin))
      .map(stripOrigin),
    bear: all
      .filter((c) => keepFor(c, "bear", c._origin))
      .map(stripOrigin),
  };
}

function keepFor(
  c: BullBearCase & { _origin: "bull" | "bear" | "base" },
  kind: ScenarioKind,
  origin: "bull" | "bear" | "base",
): boolean {
  const cat = (c.category || "").toLowerCase();
  if (kind === "base") {
    // Explicit base_cases always belong to base; otherwise fall back to
    // a neutral/structural category match on a bull/bear-origin case.
    if (origin === "base") return true;
    return cat.includes("neutral") || cat.includes("base") || cat.includes("structural");
  }
  // base-origin cases never leak into the bull/bear buckets.
  if (origin === "base") return false;
  if (kind === "bull") {
    if (cat.includes("bull") || cat.includes("tailwind") || cat.includes("opportunity") ||
        cat.includes("upside") || cat.includes("reinforcement")) return true;
    if (cat.includes("bear") || cat.includes("headwind") || cat.includes("downside") ||
        cat.includes("rebuttal") || cat.includes("risk")) return false;
    return origin === "bull";
  }
  // bear
  if (cat.includes("bear") || cat.includes("headwind") || cat.includes("downside") ||
      cat.includes("rebuttal") || cat.includes("risk")) return true;
  if (cat.includes("bull") || cat.includes("tailwind") || cat.includes("opportunity") ||
      cat.includes("upside") || cat.includes("reinforcement")) return false;
  return origin === "bear";
}

function stripOrigin<T extends { _origin?: unknown }>(c: T): Omit<T, "_origin"> {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { _origin, ...rest } = c;
  return rest as Omit<T, "_origin">;
}

/**
 * Pick the per-scenario assumption bundle from scenario_detail for a
 * given scenario kind. Returns null if the bundle is absent (pre-Phase-
 * 7.5 rows, ETFs, or scenarios the LA didn't fully populate).
 */
export function pickAssumptions(
  scenarioDetail: ScenarioDetail | null | undefined,
  kind: ScenarioKind,
): ScenarioAssumptions | null {
  const bundle = scenarioDetail?.per_scenario_assumptions?.[kind];
  return bundle ?? null;
}

/**
 * Pick the per-scenario method-price map for a given scenario kind.
 * Returns null when the map is absent or all values are null.
 */
export function pickMethodPrices(
  scenarioDetail: ScenarioDetail | null | undefined,
  kind: ScenarioKind,
): PerScenarioMethodPriceMap | null {
  const m = scenarioDetail?.per_scenario_method_prices?.[kind];
  if (!m) return null;
  const hasAny = Object.values(m).some((v) => typeof v === "number");
  return hasAny ? m : null;
}

/**
 * Read the blended price for a scenario kind. Falls back through
 * legacy field locations so pre-Phase-7.5 rows still get something.
 */
export function pickBlendedPrice(
  scenarioDetail: ScenarioDetail | null | undefined,
  legacyScenarios: any,
  kind: ScenarioKind,
): number | null {
  const fromDetail = scenarioDetail?.per_scenario_blended_prices?.[kind];
  if (typeof fromDetail === "number") return fromDetail;
  const fromLegacy = legacyScenarios?.[kind]?.price;
  if (typeof fromLegacy === "number") return fromLegacy;
  return null;
}

/**
 * Read scenario probabilities, with sensible fallbacks. Returns
 * { bull, base, bear } each in [0, 1], or nulls when unknown.
 */
export function pickProbabilities(
  ck: any,
  legacyScenarios: any,
): Record<ScenarioKind, number | null> {
  const probs = ck?.scenario_probabilities;
  if (probs && typeof probs.bull === "number") {
    return {
      bull: probs.bull,
      base: probs.base ?? null,
      bear: probs.bear ?? null,
    };
  }
  // Fall back to legacy `scenarios.{kind}.weight` (Phase < 7.5)
  return {
    bull: typeof legacyScenarios?.bull?.weight === "number" ? legacyScenarios.bull.weight : null,
    base: typeof legacyScenarios?.base?.weight === "number" ? legacyScenarios.base.weight : null,
    bear: typeof legacyScenarios?.bear?.weight === "number" ? legacyScenarios.bear.weight : null,
  };
}

/** Friendly display label for each scenario kind. */
export const SCENARIO_LABEL: Record<ScenarioKind, string> = {
  bull: "Bull",
  base: "Base",
  bear: "Bear",
};

/** Tone color CSS variable for each scenario kind. */
export const SCENARIO_TONE: Record<ScenarioKind, string> = {
  bull: "var(--tone-good, #4ade80)",
  base: "var(--tone-warn, #fbbf24)",
  bear: "var(--tone-bad, #f87171)",
};

/** Subtle background tint per scenario, for card accents. */
export const SCENARIO_TINT: Record<ScenarioKind, string> = {
  bull: "rgba(74, 222, 128, 0.06)",
  base: "rgba(251, 191, 36, 0.06)",
  bear: "rgba(248, 113, 113, 0.06)",
};

/** Filled emoji-style indicator per scenario for compact headers. */
export const SCENARIO_DOT: Record<ScenarioKind, string> = {
  bull: "▲",
  base: "■",
  bear: "▼",
};
