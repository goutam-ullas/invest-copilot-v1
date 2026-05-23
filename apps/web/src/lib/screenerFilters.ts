// Shared helpers for rendering NL-screener "filters applied" chips, so the
// Research and Opportunities surfaces show how a natural-language query was
// interpreted (incl. the GARP/PEG factor-proxy mapping) consistently.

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
