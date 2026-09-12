/** Formatting shared by the consultation, the expectations blocks and the public read. No imports. */
export const fmtPct = (v: number | null | undefined, digits = 1): string =>
  v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
export const fmtLevel = (v: number | null | undefined, unit: string): string =>
  v == null || Number.isNaN(v) ? "—" : unit === "ratio" ? `${(v * 100).toFixed(1)}%` : fmtPct(v);
export const fmtUsd = (v: number | null | undefined): string =>
  v == null || Number.isNaN(v) ? "—" : `$${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
export const humanize = (id: string) => id.replace(/_/g, " ");
