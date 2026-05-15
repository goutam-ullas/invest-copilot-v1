/**
 * approachHelpers — 2026-05-15.
 *
 * Tiny pure helpers for deriving a one-line "approach description"
 * from `checklist.canonical_targets.source` (or `checklist.triad_source`
 * legacy field). Shared between the Thesis tab's MethodologySummary
 * and the Valuation tab's MethodologyFrame so both surfaces describe
 * the LA's chosen approach identically.
 */

export function approachLabel(triadSource: string | null | undefined): string | null {
  if (triadSource === "blended_multi_method") return "Blended multi-method";
  if (triadSource === "segment_weighted") return "Segment SOTP";
  if (triadSource === "aggregate_dcf") return "Aggregate DCF";
  if (triadSource === "forward_pe_only") return "Forward P/E anchor";
  return null;
}

export function approachDescription(
  triadSource: string | null | undefined,
  targetIsProbWeighted?: boolean,
): string | null {
  if (!triadSource) {
    return targetIsProbWeighted
      ? "Probability-weighted expected price: bull × p_bull + base × p_base + bear × p_bear."
      : null;
  }
  if (triadSource === "blended_multi_method") {
    return "Blended multi-method target: probability-weighted blend of DCF + Forward P/E + consensus + peer regression. Bull/bear scaled from the DCF scenarios' dispersion ratio.";
  }
  if (triadSource === "segment_weighted") {
    return "Segment-weighted sum-of-parts: bull/base/bear projected per business segment with per-segment revenue + margin, then probability-weighted.";
  }
  if (triadSource === "aggregate_dcf") {
    return "Aggregate single-company DCF (bull/base/bear), then probability-weighted. Used when blended and segment data aren't available.";
  }
  if (triadSource === "forward_pe_only") {
    return "Forward P/E anchor — banks / REITs / insurance, where traditional DCF doesn't apply. Base = consensus NTM EPS × sector median P/E.";
  }
  return null;
}
