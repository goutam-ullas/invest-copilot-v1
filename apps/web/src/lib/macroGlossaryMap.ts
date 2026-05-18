/**
 * Map macro_panel indicator keys to glossary terms. Used by
 * IndicatorTile to attach a tooltip explaining the acronym.
 *
 * Unknown indicators return null and the tile renders without a (?)
 * icon. Add new mappings here as new series ship.
 */

import type { GlossaryTerm } from "./glossary";

const INDICATOR_TO_GLOSSARY: Record<string, GlossaryTerm> = {
  // Rates
  dgs10: "macro_dgs10",
  dgs2: "macro_dgs10",
  t10y2y: "macro_t10y2y",
  fedfunds: "macro_fedfunds",
  // International rate series share the 10Y Treasury explainer (same idea, different country).
  de_10y_monthly: "macro_dgs10",
  gb_10y_monthly: "macro_dgs10",
  jp_10y_monthly: "macro_dgs10",
  ecb_depo_rate: "macro_fedfunds",
  ecb_main_rate: "macro_fedfunds",
  boe_rate: "macro_fedfunds",
  boj_rate: "macro_fedfunds",

  // Credit
  bamlh0a0hym2: "macro_hy_oas",
  eu_hy_oas: "macro_hy_oas",
  bamlc0a0cm: "macro_hy_oas",

  // Cycle
  recproba: "macro_recproba",
  uslsind: "macro_lei",
  usphci: "macro_lei",
  lei_yoy: "macro_lei",

  // Inflation
  cpiaucsl: "macro_cpi",
  cpilfesl: "macro_cpi",
  pcepi: "macro_cpi",
  eu_cpi_yoy: "macro_cpi",
  gb_cpi_yoy: "macro_cpi",
  jp_cpi_yoy: "macro_cpi",
  cn_cpi_yoy: "macro_cpi",

  // Activity
  napm: "macro_ism_pmi",
  ismpm: "macro_ism_pmi",
  ism_mfg: "macro_ism_pmi",

  // Cross-asset
  vixcls: "macro_vix",
  dtwexbgs: "macro_dxy",
  dxy: "macro_dxy",

  // Geopolitics
  gpr_index: "macro_gpr",
  usepuindxd: "macro_gpr",
};

export function glossaryTermForIndicator(indicator: string): GlossaryTerm | null {
  const key = indicator.toLowerCase();
  return INDICATOR_TO_GLOSSARY[key] ?? null;
}
