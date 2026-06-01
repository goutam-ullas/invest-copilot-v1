/**
 * Shared verdict-lens + compact formatters for the mobile surfaces.
 * Mirrors the web's POSITIVE/NEUTRAL/NEGATIVE → Undervalued/Fair/Overvalued lens.
 */
export type Tone = "good" | "warn" | "bad";

export function viewTone(view?: string | null): { tone: Tone; label: string } {
  const v = (view ?? "").toUpperCase();
  if (v === "POSITIVE") return { tone: "good", label: "Undervalued" };
  if (v === "NEGATIVE") return { tone: "bad", label: "Overvalued" };
  return { tone: "warn", label: "Fair value" };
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

export function pnlTone(v?: number | null): Tone {
  if (typeof v !== "number") return "warn";
  return v >= 0 ? "good" : "bad";
}
