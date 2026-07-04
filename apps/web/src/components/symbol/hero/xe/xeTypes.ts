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
};

export type XeChecklist = {
  engine?: string | null;              // 'expectations_engine:v1' when engine-authored
  variant_perception?: string | null;
  expected_return?: XeExpectedReturn | null;
  stress_summary?: {
    fair_value_p10?: number | null;
    fair_value_p50?: number | null;
    fair_value_p90?: number | null;
    expected_price?: number | null;
    spot?: number | null;
  } | null;
  scenarios?: XeScenario[] | null;
  narrative?: XeNarrative | null;
  p_beat_sector_pct?: number | null;
  /** Per-driver posteriors {mean, sd} keyed growth_y1|growth_2_5|margin|terminal.
   *  Seeds the Phase-C2 "form your own view" driver sliders. */
  driver_posteriors?: Record<string, { mean?: number | null; sd?: number | null }> | null;
};

/** Is this checklist authored by the Expectations Engine? */
export function isEngineChecklist(ck: any): boolean {
  return !!ck && ck.engine === "expectations_engine:v1";
}
