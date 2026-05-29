"use client";

/**
 * Phase 7.23l — three-segment scenario bar with per-scenario dollar targets.
 *
 * Replaces the old two-segment Bull/Bear probability bar (which had a bug
 * where `Math.round(probability_bull)` on a 0.0-1.0 fraction rendered as
 * "1 vs 99" on every card).
 *
 * Rendering rules:
 *  - Both scenario_probabilities AND per_scenario_blended_prices must be
 *    populated. If either is missing, the component returns null (caller
 *    should suppress the whole section rather than render a fake bar).
 *  - Segments are sized proportional to probability, showing percent
 *    label + dollar target beneath each.
 *  - Order is Bear → Base → Bull (left to right) so the dollar targets
 *    beneath read as an ascending price axis (low on the left, high on
 *    the right) — the natural number-line convention for a price range.
 *  - Bull is always green, Base amber, Bear red.
 */

import type {
  ScenarioProbabilities,
  PerScenarioBlendedPrices,
} from "@/lib/types";

type Props = {
  probabilities?: ScenarioProbabilities | null;
  prices?: PerScenarioBlendedPrices | null;
  /** Compact mode: smaller font, no dollar row */
  compact?: boolean;
  /** Format a dollar value for display (default: $XXX with no decimals) */
  formatPrice?: (v: number) => string;
};

const DEFAULT_FMT = (v: number) => `$${v.toFixed(v < 10 ? 2 : 0)}`;

export function ScenarioBar({
  probabilities,
  prices,
  compact = false,
  formatPrice = DEFAULT_FMT,
}: Props) {
  // Validate: both sides must be present with numeric fields.
  if (!probabilities || !prices) return null;
  const { bull: pb, base: pba, bear: pbe } = probabilities;
  if (!isFiniteNumber(pb) || !isFiniteNumber(pba) || !isFiniteNumber(pbe)) return null;

  const { bull: bullPrice, base: basePrice, bear: bearPrice } = prices;
  if (!isFiniteNumber(bullPrice) || !isFiniteNumber(basePrice) || !isFiniteNumber(bearPrice)) {
    return null;
  }

  // Sum-to-1 sanity — LA guarantees this via reconciler, but defend
  // against drift (allow ±2% slop).
  const sum = pb + pba + pbe;
  if (sum < 0.95 || sum > 1.05) return null;

  const pct = (v: number) => Math.max(0, Math.min(100, Math.round(v * 100)));
  const bullPct = pct(pb);
  const basePct = pct(pba);
  const bearPct = pct(pbe);

  const labelFont = compact ? "0.6rem" : "0.68rem";
  const priceFont = compact ? "0.6rem" : "0.66rem";
  const barHeight = compact ? 4 : 6;

  return (
    <div style={{ margin: compact ? "4px 0" : "8px 0", fontSize: labelFont }}>
      {/* Probability row — Bear → Base → Bull (ascending price axis) */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          marginBottom: 4,
          fontWeight: 600,
          letterSpacing: "0.01em",
        }}
      >
        <span style={{ color: "var(--tone-bad)" }}>Bear {bearPct}%</span>
        <span style={{ color: "var(--tone-warn)" }}>Base {basePct}%</span>
        <span style={{ color: "var(--tone-good)" }}>Bull {bullPct}%</span>
      </div>

      {/* Stacked segmented bar — Bear → Base → Bull (low → high) */}
      <div
        style={{
          display: "flex",
          height: barHeight,
          borderRadius: 3,
          overflow: "hidden",
          background: "var(--bg-inset)",
        }}
      >
        <div
          style={{
            width: `${bearPct}%`,
            background: "#f87171",
            borderRight: basePct > 0 ? "1px solid rgba(0,0,0,0.25)" : undefined,
          }}
        />
        <div
          style={{
            width: `${basePct}%`,
            background: "#fbbf24",
            borderRight: bullPct > 0 ? "1px solid rgba(0,0,0,0.25)" : undefined,
          }}
        />
        <div style={{ width: `${bullPct}%`, background: "#4ade80" }} />
      </div>

      {/* Dollar-target row (suppressed in compact mode) — bear/base/bull
          ascending so prices read low → high left to right. */}
      {!compact && (
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            marginTop: 4,
            color: "var(--muted)",
            fontSize: priceFont,
          }}
        >
          <span>{formatPrice(bearPrice)}</span>
          <span>{formatPrice(basePrice)}</span>
          <span>{formatPrice(bullPrice)}</span>
        </div>
      )}
    </div>
  );
}

function isFiniteNumber(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}
