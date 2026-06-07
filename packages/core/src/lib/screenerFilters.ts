// Shared helpers for rendering NL-screener "filters applied" chips, so the
// Research and Opportunities surfaces show how a natural-language query was
// interpreted (incl. the GARP/PEG factor-proxy mapping) consistently.

// One-click preset screens (shared by the Research + Opportunities search
// bars). Each exercises real screener capabilities — literal PEG/EPS-growth,
// market-cap thresholds, sector + value/quality/momentum/dividend factors.
export const SCREEN_PRESETS: { label: string; query: string }[] = [
  { label: "GARP", query: "GARP: EPS growth >= 15%, PEG < 1.5, market cap > $5B" },
  { label: "Quality value", query: "large-cap quality value stocks with P/E under 18" },
  { label: "Dividend income", query: "dividend stocks with yield above 3%, market cap > $10B" },
  { label: "High growth tech", query: "technology stocks with EPS growth >= 20%" },
  { label: "Cheap large caps", query: "large cap stocks with P/E under 15" },
  { label: "Momentum leaders", query: "large-cap momentum stocks" },
];

export const FILTER_FIELD_LABEL: Record<string, string> = {
  market_cap: "mcap",
  score_growth: "growth",
  score_value: "value",
  score_quality: "quality",
  score_momentum: "momentum",
  pe_fwd: "P/E",
  ps_fwd: "P/S",
  ev_ebitda: "EV/EBITDA",
  div_yield: "yield",
  vol_1y: "vol",
  price: "price",
  sector: "sector",
  industry: "industry",
  peg: "PEG",
  eps_growth: "EPS growth",
  roe: "ROE",
};

export function fmtFilterChip(f: { field: string; operator: string; value: unknown }): string {
  const label = FILTER_FIELD_LABEL[f.field] || f.field;
  const op = f.operator;
  const v = f.value;
  if (f.field === "sector" || f.field === "industry") return `${label} = ${v}`;
  if (f.field === "market_cap" && typeof v === "number") {
    const cap =
      v >= 1e12 ? `$${(v / 1e12).toFixed(1)}T`
      : v >= 1e9 ? `$${(v / 1e9).toFixed(0)}B`
      : `$${(v / 1e6).toFixed(0)}M`;
    return `${label} ${op} ${cap}`;
  }
  if ((f.field === "div_yield" || f.field === "eps_growth") && typeof v === "number") {
    return `${label} ${op} ${(v * 100).toFixed(1)}%`;
  }
  if (typeof v === "number") return `${label} ${op} ${Number.isInteger(v) ? v : v.toFixed(2)}`;
  return `${label} ${op} ${v}`;
}
