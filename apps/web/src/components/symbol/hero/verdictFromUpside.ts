/**
 * verdictFromUpside — the single source of truth for the UNDERVALUED / FAIR
 * VALUE / OVERVALUED label from an expected price vs the live price.
 *
 * Used by BOTH Dawo's call and the user's "Your View" twin so the two labels
 * can never drift (a ±10% band, matching the hero's own threshold).
 */

export type VerdictLabel = "UNDERVALUED" | "FAIR VALUE" | "OVERVALUED";

export function verdictFromUpside(
  expected: number | null | undefined,
  currentPrice: number | null | undefined,
): { label: VerdictLabel; upsidePct: number | null } {
  if (
    expected == null || currentPrice == null ||
    !Number.isFinite(expected) || !Number.isFinite(currentPrice) || currentPrice <= 0
  ) {
    return { label: "FAIR VALUE", upsidePct: null };
  }
  const up = expected / currentPrice - 1;
  const label: VerdictLabel = up >= 0.10 ? "UNDERVALUED" : up <= -0.10 ? "OVERVALUED" : "FAIR VALUE";
  return { label, upsidePct: up * 100 };
}
