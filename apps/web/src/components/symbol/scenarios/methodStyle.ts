/**
 * methodStyle — shared rendering vocabulary for the valuation-method
 * segmented bar (DCF / Forward P/E / peer / sell-side PT / PEG).
 *
 * Extracted from MethodologyFrame.tsx (Interactive Valuation Phase 1) so the
 * read-only `MethodologyFrame` weights bar and the editable canvas
 * `MethodWeightBar` share ONE source of colors + flagged-method treatment +
 * pretty labels — no forked styling, no drift between the two surfaces.
 */

/** Per-method segment fill. Muted, low-saturation tints (house rule: color
 *  carries identity here, not risk). */
export const METHOD_BAR_COLORS: Record<string, string> = {
  dcf: "rgba(26, 143, 212, 0.55)",
  forward_pe: "rgba(74, 222, 128, 0.5)",
  peer: "rgba(251, 191, 36, 0.5)",
  consensus_pt: "rgba(168, 139, 250, 0.5)",
  consensus: "rgba(168, 139, 250, 0.5)",
  peg: "rgba(156, 163, 175, 0.45)",
};

export function methodBarColor(k: string): string {
  return METHOD_BAR_COLORS[k.toLowerCase()] || "rgba(156, 163, 175, 0.4)";
}

/** Diagonal hatch fill used for a method flagged in `method_limits` (the
 *  analyst declared it unreliable for this name). Same treatment both
 *  surfaces use. */
export function methodFlaggedFill(k: string): string {
  const base = methodBarColor(k);
  return `repeating-linear-gradient(45deg, ${base} 0 4px, var(--bg-inset) 4px 8px)`;
}

export function prettyMethod(m: string): string {
  const k = String(m || "").toLowerCase();
  if (k === "dcf") return "DCF";
  if (k === "forward_pe") return "Fwd P/E";
  if (k === "peer") return "Peer";
  if (k === "consensus") return "Cons EPS";
  if (k === "consensus_pt") return "Cons PT";
  if (k === "peg") return "PEG";
  return m;
}

/** Canonical method order — matches `_DEFAULT_METHOD_WEIGHTS` on the backend. */
export const METHOD_ORDER = ["dcf", "forward_pe", "peer", "consensus_pt", "peg"] as const;
