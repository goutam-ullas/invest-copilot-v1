/**
 * verdictFromUpside — the single source of truth for the model-gap label from
 * an expected price vs the live price.
 *
 * Used by BOTH Dawo's call and the user's "Your View" twin so the two labels
 * can never drift (a ±10% band, matching the hero's own threshold).
 */

export type VerdictLabel = "MODEL ABOVE PRICE" | "NEAR MODEL RANGE" | "MODEL BELOW PRICE";

export function verdictFromUpside(
  expected: number | null | undefined,
  currentPrice: number | null | undefined,
): { label: VerdictLabel; upsidePct: number | null } {
  if (
    expected == null || currentPrice == null ||
    !Number.isFinite(expected) || !Number.isFinite(currentPrice) || currentPrice <= 0
  ) {
    return { label: "NEAR MODEL RANGE", upsidePct: null };
  }
  const up = expected / currentPrice - 1;
  const label: VerdictLabel = up >= 0.10 ? "MODEL ABOVE PRICE" : up <= -0.10 ? "MODEL BELOW PRICE" : "NEAR MODEL RANGE";
  return { label, upsidePct: up * 100 };
}
