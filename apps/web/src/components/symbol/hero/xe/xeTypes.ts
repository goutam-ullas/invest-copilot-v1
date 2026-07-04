/**
 * Shapes the Expectations-Engine compat adapter writes into
 * analyst_research.thesis_json.checklist (read here as `checklist_json`). All
 * fields optional — the panel degrades gracefully to whatever is present.
 */

export type XeTrigger = {
  metric?: string | null;              // revenue_growth_yoy | operating_margin | price_return
  comparator?: string | null;          // below | above
  threshold?: number | null;
  unit?: string | null;                // pct | usd
  deadline?: string | null;            // ISO date
  dominant_driver?: string | null;
  rationale?: string | null;
};

export type XeScenario = {
  kind?: string | null;                // bear | base | bull
  band?: string | null;                // p10 | p50 | p90
  probability?: number | null;
  fair_value?: number | null;
  upside_pct?: number | null;
  dominant_driver?: string | null;
  driver_readout?: string | null;
  trigger?: XeTrigger | null;
};

export type XeExpectedReturn = {
  carry?: number | null;
  fundamental?: number | null;
  rerating?: number | null;
  expected_return?: number | null;
};

export type XeNarrative = {
  available?: boolean | null;
  thesis?: string | null;
  variant_perception?: string | null;
  pre_mortem?: string | null;
  numbers_only_reason?: string | null;
  whats_priced_in?: string | null;
  bull_case?: string | null;
  bear_case?: string | null;
  key_risks?: string | null;
};

export type XeChecklist = {
  engine?: string | null;              // 'expectations_engine:v1' when engine-authored
  variant_perception?: string | null;
  expected_return?: XeExpectedReturn | null;
  stress_summary?: {
    fair_value_p10?: number | null;
    fair_value_p25?: number | null;
    fair_value_p50?: number | null;
    fair_value_p75?: number | null;
    fair_value_p90?: number | null;
    expected_price?: number | null;
    spot?: number | null;
  } | null;
  /** The engine's valuation "frame" — base-rate cohort + method (the analogue of
   *  the LA's select_framework). */
  frame?: { cohort?: string | null; sector?: string | null; method?: string | null } | null;
  scenarios?: XeScenario[] | null;
  narrative?: XeNarrative | null;
  p_beat_sector_pct?: number | null;
  /** Per-driver posteriors {mean, sd} keyed growth_y1|growth_2_5|margin|terminal.
   *  Seeds the Phase-C2 "form your own view" driver sliders. */
  driver_posteriors?: Record<string, { mean?: number | null; sd?: number | null }> | null;
  /** HARD abstention — the engine declined to take a position. The band below is
   *  context, not a call. */
  abstained?: boolean | null;
  abstain_reasons?: string[] | null;
  /** CONTESTED — published, but the blind graders genuinely disagree, so it's a
   *  low-conviction, deliberately-wide read. */
  contested?: boolean | null;
  contested_reasons?: string[] | null;
  contested_detail?: { driver?: string | null; iqr?: number | null } | null;
};

/** Is this checklist authored by the Expectations Engine? */
export function isEngineChecklist(ck: any): boolean {
  return !!ck && ck.engine === "expectations_engine:v1";
}

/** Map an engine reason code to a plain-English clause (for the abstain/contest
 *  banners). Falls through to a de-underscored version of the raw code. */
export function reasonLabel(code: string): string {
  const map: Record<string, string> = {
    seats_contested: "the graders disagree on the drivers",
    seats_disagree: "the graders disagree too widely to call",
    sparse_cohort: "the base-rate history behind this name is too thin",
    prior_not_invertible: "this sector isn't valued by the cash-flow model",
    aggregate_not_invertible: "the drivers couldn't be re-anchored to a fair value",
    collapsed_band: "the distribution collapsed (no usable spread)",
    degenerate_p50: "the fair value came out degenerate",
    too_few_seats: "too few independent graders weighed in",
    below_naive_skill: "the engine has no measured edge on names like this",
  };
  const key = code.replace(/^integrity:/, "");
  return map[key] || key.replace(/_/g, " ");
}
