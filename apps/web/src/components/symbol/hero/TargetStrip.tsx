"use client";

/**
 * TargetStrip — horizontal rail showing Bear / Now / Base (Dawo) /
 * Consensus / Street high on a single red→amber→green gradient.
 *
 * Extracted from the now-retired ConvictionCompass. Used as the
 * full-width spine at the bottom of the Phase 7.1 hero.
 *
 * Graceful degradation: any missing price hides its marker but
 * keeps the rail + remaining markers. When fewer than 2 markers
 * are available the strip returns null.
 *
 * Label collision: if two markers within LABEL_COLLISION_PX share
 * the same side (above/below), the later one flips to the opposite
 * side. Multi-pass to resolve chains.
 *
 * Pure SVG, no chart library.
 */

import React, { useEffect, useRef, useState } from "react";

export type TargetStripProps = {
  currentPrice?: number | null;
  bearPrice?: number | null;
  /**
   * Dawo's headline reconciled target (expected_price ?? target_base).
   * Rendered as the "Target" marker — the multi-method blend the hero
   * also displays. Replaces the earlier DCF-base-only marker.
   */
  targetPrice?: number | null;
  /** Bull scenario price (target_high). Matches the Scenario panel's bull card. */
  bullPrice?: number | null;
  /** Sell-side consensus target (mean). */
  consensusPrice?: number | null;
  /** Street-low target. */
  streetLowPrice?: number | null;
  /** Street-high target. */
  streetHighPrice?: number | null;
  /** Phase 7.25/B5 + 7.27/I3 — consensus provenance + bucket distribution.
   *  When populated, shown as a hover tooltip on the consensus marker
   *  ("17 analysts · 12 Buy · 3 Hold · 2 Sell · 2026-04-15 · FMP"). */
  consensusMeta?: {
    analyst_count?: number | null;
    as_of?: string | null;
    provider?: string | null;
    buy_count?: number | null;
    hold_count?: number | null;
    sell_count?: number | null;
  } | null;
  /**
   * 90-day sell-side mix migration. When present + non-null, renders a
   * compact arrow chip above the consensus marker showing how the buy-
   * share has shifted over the last 3 months. Mirrors the signal that
   * powers the `consensus_shifted` insight emitter. SymbolHero derives
   * this from the cached /engines/consensus-trend response.
   */
  ratingTrend90d?: {
    /** Signed percentage-point delta; >0 = more bullish over 90d. */
    delta_pp: number;
    /** Consensus label 90 days ago, e.g. "HOLD". Null when unchanged. */
    label_before: string | null;
    /** Current consensus label, e.g. "BUY". Null when unchanged. */
    label_after: string | null;
  } | null;
  /** View color — Target marker uses this tone. */
  viewColor?: string;
  /** Override width. Defaults to 100% of parent via SVG viewBox. */
  width?: number;
  height?: number;
};

// Geometry — the spine sits below the hero mid-split. Width defaults to
// a wide rail so markers breathe on desktop; viewBox scales to the
// container so the strip stretches full-width.
const DEFAULT_W = 720;
// Phase 7.7k — tier offset is 32px (not 22); viewBox needs to fit the
// deeper tier-1 label row on both sides without clipping into
// surrounding layout. Raised to 128 with rail centered at 62 so both
// above and below have ~60px of vertical budget (enough for tier-0
// and tier-1 label stacks with a comfortable gap).
const DEFAULT_H = 128;
const RAIL_Y = 62;
const RAIL_H = 4;
const SIDE_PAD = 36;
// Phase 7.7g — labels now carry an inline "+N%" chip after the price,
// so per-marker width is ~30% wider than before. Bump the collision
// buffer so six markers on a 720px rail still get clean vertical
// stacking without crashing labels into each other.
const LABEL_COLLISION_PX = 92;

function priceToX(price: number, minP: number, maxP: number, width: number): number {
  const span = maxP - minP || 1;
  const frac = Math.max(0, Math.min(1, (price - minP) / span));
  return SIDE_PAD + frac * (width - 2 * SIDE_PAD);
}

type Marker = {
  key: string;
  price: number;
  label: string;
  color: string;
  style: "tick" | "target" | "current";
  above?: boolean;
  /** % delta vs current price (null for the current marker itself). */
  pct?: number | null;
  /**
   * Phase 7.7i — vertical tier. 0 = adjacent to rail (default), 1 =
   * pushed one row further from the rail to avoid label collision.
   * Assigned post-flip when two markers end up on the same side of
   * the rail AND within the collision threshold, so dense clusters
   * (e.g. Bear + Street Lo + Consensus within 50px of each other)
   * still render with readable labels.
   */
  tier?: 0 | 1;
  /** Phase 7.25/B5 — optional hover tooltip for provenance etc. */
  tooltip?: string;
};

export function TargetStrip(props: TargetStripProps) {
  const {
    currentPrice,
    bearPrice,
    targetPrice,
    bullPrice,
    consensusPrice,
    streetLowPrice,
    streetHighPrice,
    consensusMeta,
    ratingTrend90d,
    viewColor = "var(--tone-warn, #fbbf24)",
    width: widthProp,
    height = DEFAULT_H,
  } = props;

  // Phase 7.31 — measure the container so the SVG viewBox matches actual
  // pixel width. Prior behavior used a fixed viewBox=720 with
  // preserveAspectRatio="none", which stretched ticks, triangles, circles,
  // and text horizontally as the page widened — the strip "looked weird"
  // at wide viewports (flat wedges, oval dots, squashed price text).
  // With a 1:1 viewBox only marker x-positions scale; glyphs render at
  // their intended pixel size at any width.
  //
  // When `width` prop is passed explicitly, honour it (tests / legacy
  // callers). Otherwise measure.
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [measured, setMeasured] = useState<number>(DEFAULT_W);
  useEffect(() => {
    if (typeof widthProp === "number") return;
    const el = wrapRef.current;
    if (!el) return;
    const apply = () => {
      const w = el.getBoundingClientRect().width;
      if (w > 0) setMeasured(Math.round(w));
    };
    apply();
    if (typeof ResizeObserver === "undefined") {
      // Older browsers: fall back to window resize events.
      window.addEventListener("resize", apply);
      return () => window.removeEventListener("resize", apply);
    }
    const ro = new ResizeObserver(apply);
    ro.observe(el);
    return () => ro.disconnect();
  }, [widthProp]);
  const width = typeof widthProp === "number" ? widthProp : measured;

  // Phase 7.25/B5 + 7.27/I3 — build the consensus provenance tooltip
  // from the meta bundle. Includes analyst count + bucket distribution
  // (Buy/Hold/Sell counts) + as-of + provider. Any part absent is
  // elided; default stays empty so the existing styling doesn't
  // render a no-op title attribute.
  const consensusTooltip = (() => {
    if (!consensusMeta) return undefined;
    const parts: string[] = [];
    const ac = consensusMeta.analyst_count;
    if (typeof ac === "number" && ac > 0) {
      parts.push(`${ac} analysts`);
    }
    // Bucket distribution: "12 Buy · 3 Hold · 2 Sell" when any count > 0.
    const bc = typeof consensusMeta.buy_count === "number" ? consensusMeta.buy_count : 0;
    const hc = typeof consensusMeta.hold_count === "number" ? consensusMeta.hold_count : 0;
    const sc = typeof consensusMeta.sell_count === "number" ? consensusMeta.sell_count : 0;
    if (bc + hc + sc > 0) {
      const bucketBits: string[] = [];
      if (bc > 0) bucketBits.push(`${bc} Buy`);
      if (hc > 0) bucketBits.push(`${hc} Hold`);
      if (sc > 0) bucketBits.push(`${sc} Sell`);
      parts.push(bucketBits.join(" · "));
    }
    if (typeof consensusMeta.as_of === "string" && consensusMeta.as_of) {
      parts.push(`as of ${consensusMeta.as_of.slice(0, 10)}`);
    }
    if (typeof consensusMeta.provider === "string" && consensusMeta.provider) {
      parts.push(consensusMeta.provider);
    }
    return parts.length ? parts.join(" · ") : undefined;
  })();

  const pricePoints = [
    bearPrice,
    currentPrice,
    targetPrice,
    bullPrice,
    consensusPrice,
    streetLowPrice,
    streetHighPrice,
  ].filter((p): p is number => typeof p === "number" && Number.isFinite(p));
  if (pricePoints.length < 2) return null;

  const minP = Math.min(...pricePoints) * 0.97;
  const maxP = Math.max(...pricePoints) * 1.03;

  // Phase 7.7g — each non-current marker carries an inline "%" delta
  // vs current so the strip replaces the separate Who Sees What panel.
  // Null-guarded when currentPrice is absent.
  const pctVs = (p: number): number | null => {
    if (typeof currentPrice !== "number" || currentPrice <= 0) return null;
    return ((p - currentPrice) / currentPrice) * 100;
  };

  const markers: Marker[] = [];
  if (typeof bearPrice === "number") {
    markers.push({
      key: "bear",
      price: bearPrice,
      label: "Bear",
      color: "var(--tone-bad, #f87171)",
      style: "tick",
      above: false,
      pct: pctVs(bearPrice),
    });
  }
  if (typeof streetLowPrice === "number") {
    markers.push({
      key: "streetLow",
      price: streetLowPrice,
      label: "Street lo",
      color: "var(--muted, #9ca3af)",
      style: "tick",
      above: false,
      pct: pctVs(streetLowPrice),
    });
  }
  if (typeof consensusPrice === "number") {
    markers.push({
      key: "consensus",
      price: consensusPrice,
      // Phase 7.25/B5 — enrich the label when analyst_count is present:
      // "Consensus (17)" communicates the sample size at a glance; the
      // full provenance string is in the tooltip below.
      label:
        consensusMeta?.analyst_count && consensusMeta.analyst_count > 0
          ? `Consensus (${consensusMeta.analyst_count})`
          : "Consensus",
      color: "var(--muted, #9ca3af)",
      style: "target",
      above: true,
      pct: pctVs(consensusPrice),
      tooltip: consensusTooltip,
    });
  }
  if (typeof streetHighPrice === "number") {
    markers.push({
      key: "streetHigh",
      price: streetHighPrice,
      label: "Street hi",
      color: "var(--muted, #9ca3af)",
      style: "tick",
      above: false,
      pct: pctVs(streetHighPrice),
    });
  }
  // Phase 7.7h — Target (Dawo's reconciled multi-method) replaces the
  // DCF-only Base marker. Bull added as a separate marker so users see
  // the full bear → target → bull dispersion at a glance.
  if (typeof targetPrice === "number") {
    markers.push({
      key: "target",
      // 2026-05-15 — relabeled "Target" → "12-mo target" so the rail
      // marker matches the verdict ribbon's relabeling and signals the
      // horizon convention explicitly.
      price: targetPrice,
      label: "12-mo target",
      color: viewColor,
      style: "target",
      above: true,
      pct: pctVs(targetPrice),
    });
  }
  if (typeof bullPrice === "number") {
    markers.push({
      key: "bull",
      price: bullPrice,
      label: "Bull",
      color: "var(--tone-good, #4ade80)",
      // Match the Target marker's triangle-above style so Dawo's
      // scenario triad (Bear tick below / Target △ above / Bull △
      // above, green) reads as one family.
      style: "target",
      above: true,
      pct: pctVs(bullPrice),
    });
  }
  if (typeof currentPrice === "number") {
    markers.push({
      key: "current",
      price: currentPrice,
      label: "Now",
      color: "var(--text, #e8eaed)",
      style: "current",
      above: true,
      pct: null,
    });
  }

  const positions = markers.map((m) => priceToX(m.price, minP, maxP, width));

  // Phase 7.7j — 4-slot greedy label assignment.
  //
  // Prior iteration's two-step (flip-then-tier) heuristic could
  // oscillate in dense clusters (3+ markers within the collision
  // window on the same natural side). This pass treats label placement
  // as four explicit slots per cluster — above-tier0, below-tier0,
  // above-tier1, below-tier1 — and walks each marker through a
  // preference-ordered list, picking the first slot not already
  // occupied by a prior marker within LABEL_COLLISION_PX.
  //
  // Pass order is x-ascending so the collision check is directional
  // and deterministic. Current-price marker (the most important
  // anchor) is assigned first so it always locks tier-0 on its natural
  // side, with the cluster arranged around it.
  type Side = "above" | "below";
  type Slot = { side: Side; tier: 0 | 1 };

  const slotOrder = (natural: Side): Slot[] => {
    const opp: Side = natural === "above" ? "below" : "above";
    // Prefer: natural t0 → opposite t0 → natural t1 → opposite t1.
    // Keeps labels close to the rail when possible; flips sides before
    // jumping to a further tier so the visual is compact.
    return [
      { side: natural, tier: 0 },
      { side: opp, tier: 0 },
      { side: natural, tier: 1 },
      { side: opp, tier: 1 },
    ];
  };

  const placements: (Slot | null)[] = markers.map(() => null);

  // Order: current-price first (anchors the strip), then remaining
  // markers ordered left-to-right by x position.
  const idxsByX = [...markers.keys()].sort((a, b) => positions[a] - positions[b]);
  const currentFirst = [
    ...idxsByX.filter((i) => markers[i].style === "current"),
    ...idxsByX.filter((i) => markers[i].style !== "current"),
  ];

  for (const idx of currentFirst) {
    const natural: Side = markers[idx].above === false ? "below" : "above";
    const order = slotOrder(natural);
    let picked: Slot | null = null;
    for (const slot of order) {
      const conflict = placements.some((p, otherIdx) => {
        if (p === null) return false;
        if (otherIdx === idx) return false;
        return (
          p.side === slot.side &&
          p.tier === slot.tier &&
          Math.abs(positions[otherIdx] - positions[idx]) < LABEL_COLLISION_PX
        );
      });
      if (!conflict) {
        picked = slot;
        break;
      }
    }
    // All four slots taken (5+ markers inside one collision window —
    // theoretical with 7 markers, practically unlikely). Degrade to
    // natural side, tier 1, and accept the overlap.
    placements[idx] = picked ?? { side: natural, tier: 1 };
  }

  // Apply placements back onto the marker records so downstream
  // rendering logic keeps its old shape.
  markers.forEach((m, i) => {
    const p = placements[i]!;
    m.above = p.side === "above";
    m.tier = p.tier;
  });

  return (
    <div ref={wrapRef} style={{ width: "100%" }}>
    <svg
      width="100%"
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      style={{ overflow: "visible", display: "block" }}
    >
      <defs>
        <linearGradient id="target-strip-gradient" x1="0" x2="1" y1="0" y2="0">
          <stop offset="0%" stopColor="var(--tone-bad, #f87171)" stopOpacity="0.55" />
          <stop offset="35%" stopColor="var(--tone-warn, #fbbf24)" stopOpacity="0.45" />
          <stop offset="65%" stopColor="var(--tone-warn, #fbbf24)" stopOpacity="0.45" />
          <stop offset="100%" stopColor="var(--tone-good, #4ade80)" stopOpacity="0.55" />
        </linearGradient>
      </defs>

      <rect
        x={SIDE_PAD}
        y={RAIL_Y}
        width={width - 2 * SIDE_PAD}
        height={RAIL_H}
        fill="url(#target-strip-gradient)"
        rx={RAIL_H / 2}
      />

      {markers.map((m, i) => (
        <TargetMarker
          key={m.key}
          x={positions[i]}
          price={m.price}
          label={m.label}
          color={m.color}
          style={m.style}
          above={m.above ?? true}
          pct={m.pct ?? null}
          tier={m.tier ?? 0}
          tooltip={m.tooltip}
        />
      ))}

      {/* 90-day rating-trend badge, anchored to the consensus marker x.
          Renders above the rail at y ≈ 8 so it sits clear of label tiers
          0 and 1. Skipped entirely when ratingTrend90d is null OR the
          delta rounds to zero (`<0.5pp` = noise; surfaces nothing rather
          than a misleading "no change" chip). */}
      {(() => {
        if (!ratingTrend90d) return null;
        const consensusIdx = markers.findIndex((m) => m.key === "consensus");
        if (consensusIdx < 0) return null;
        const cx = positions[consensusIdx];
        const dp = ratingTrend90d.delta_pp;
        if (Math.abs(dp) < 0.5) return null;
        const arrow = dp > 0 ? "↑" : dp < 0 ? "↓" : "→";
        const fg =
          dp >= 5
            ? "var(--tone-good, #4ade80)"
            : dp <= -5
            ? "var(--tone-bad, #f87171)"
            : "var(--muted, #9ca3af)";
        const bg =
          dp >= 5
            ? "rgba(74,222,128,0.12)"
            : dp <= -5
            ? "rgba(248,113,113,0.12)"
            : "rgba(255,255,255,0.06)";
        const label = `${arrow} ${dp >= 0 ? "+" : ""}${dp.toFixed(0)}pp`;
        const labelChars = label.length;
        const chipW = labelChars * 5.4 + 14;
        const chipH = 14;
        const chipX = cx - chipW / 2;
        const chipY = 4; // sits at the very top of the viewBox
        const direction = dp > 0 ? "bullish" : "bearish";
        const tooltipBits = [
          `Sell-side mix shifted ${dp >= 0 ? "+" : ""}${dp.toFixed(1)}pp ${direction} over 3 months`,
        ];
        if (ratingTrend90d.label_before && ratingTrend90d.label_after) {
          tooltipBits.push(`${ratingTrend90d.label_before} → ${ratingTrend90d.label_after}`);
        }
        return (
          <g>
            <title>{tooltipBits.join(" · ")}</title>
            <rect
              x={chipX}
              y={chipY}
              width={chipW}
              height={chipH}
              rx={3}
              fill={bg}
              stroke={fg}
              strokeOpacity={0.35}
              strokeWidth={0.75}
            />
            <text
              x={cx}
              y={chipY + chipH - 4}
              fontSize={9}
              fontWeight={700}
              fill={fg}
              textAnchor="middle"
              style={{ letterSpacing: "0.02em" }}
            >
              {label}
            </text>
          </g>
        );
      })()}
    </svg>
    </div>
  );
}

function TargetMarker({
  x,
  price,
  label,
  color,
  style,
  above,
  pct,
  tier,
  tooltip,
}: {
  x: number;
  price: number;
  label: string;
  color: string;
  style: "tick" | "target" | "current";
  above: boolean;
  /** % vs current — null for the current marker itself. */
  pct: number | null;
  /** 0 = adjacent to rail, 1 = one row further out (collision fallback). */
  tier: 0 | 1;
  /** Phase 7.25/B5 — provenance tooltip (e.g. "17 analysts · 2026-04-15 · FMP"). */
  tooltip?: string;
}) {
  const railMid = RAIL_Y + RAIL_H / 2;
  const tickUp = style === "current" ? 13 : style === "target" ? 10 : 7;
  const tickDown = style === "current" ? 13 : 0;
  const shortLabel = label.toUpperCase();
  const priceStr = `$${price >= 100 ? price.toFixed(0) : price.toFixed(2)}`;
  // Phase 7.7i — tier offset. Labels at tier 1 move a full "row" (price
  // + small-caps label + 4px padding ≈ 22px) further from the rail so
  // clustered markers on the same side still read cleanly. SVG has
  // `overflow: visible` so spilling beyond the viewBox is fine.
  // Phase 7.7k — bumped 22 → 32 so tier-0 and tier-1 label rows don't
  // touch each other. The label block (small-caps + price + pct chip)
  // is ~22px tall, so a 22px offset leaves zero gap between rows and
  // the labels read as a single stacked block. 32px gives ~10px of
  // breathing room between tier-0 and tier-1 baselines.
  const tierOffset = tier * 32;

  // Phase 7.7g — tone the % chip independent of marker color so upside
  // vs downside reads at a glance regardless of whether the marker is
  // bull/bear/neutral. Tiny absolute values (<1.5pp) are muted so we
  // don't saturate the eye with "+0.3%".
  const pctColor =
    pct === null
      ? null
      : Math.abs(pct) < 1.5
      ? "var(--muted, #9ca3af)"
      : pct >= 0
      ? "var(--tone-good, #4ade80)"
      : "var(--tone-bad, #f87171)";
  const pctStr = pct === null ? "" : `${pct >= 0 ? "+" : ""}${pct.toFixed(0)}%`;

  return (
    <g>
      <title>{`${label}: $${price.toFixed(2)}${pct !== null ? ` (${pct >= 0 ? "+" : ""}${pct.toFixed(1)}% vs current)` : ""}${tooltip ? ` — ${tooltip}` : ""}`}</title>

      {style === "current" ? (
        <>
          <line
            x1={x}
            y1={railMid - tickUp}
            x2={x}
            y2={railMid + tickDown}
            stroke={color}
            strokeWidth={2.5}
          />
          <circle
            cx={x}
            cy={railMid}
            r={5}
            fill={color}
            stroke="var(--bg, #0a0b0d)"
            strokeWidth={1.5}
          />
        </>
      ) : style === "target" ? (
        <polygon
          points={`${x - 5.5},${railMid - tickUp - 2} ${x + 5.5},${railMid - tickUp - 2} ${x},${railMid - 2}`}
          fill={color}
        />
      ) : (
        <line
          x1={x}
          y1={railMid - tickUp}
          x2={x}
          y2={railMid + tickUp - 2}
          stroke={color}
          strokeWidth={2}
        />
      )}

      {above ? (
        <>
          {/* tier 1 adds an optional connector line so the price label
              doesn't float visually detached from its marker. */}
          {tier === 1 && (
            <line
              x1={x}
              y1={railMid - tickUp - 2}
              x2={x}
              y2={railMid - tickUp - tierOffset}
              stroke={color}
              strokeOpacity={0.35}
              strokeWidth={1}
              strokeDasharray="1 2"
            />
          )}
          <text
            x={x}
            y={railMid - tickUp - 17 - tierOffset}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={12}
            fontWeight={700}
            textAnchor="middle"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            <tspan>{priceStr}</tspan>
            {pctColor && (
              <tspan dx={6} fill={pctColor} fontSize={10} fontWeight={600}>
                {pctStr}
              </tspan>
            )}
          </text>
          <text
            x={x}
            y={railMid - tickUp - 5 - tierOffset}
            fill="var(--muted, #9ca3af)"
            fontSize={8.5}
            textAnchor="middle"
            style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}
          >
            {shortLabel}
          </text>
        </>
      ) : (
        <>
          {tier === 1 && (
            <line
              x1={x}
              y1={railMid + tickUp + 2}
              x2={x}
              y2={railMid + tickUp + tierOffset}
              stroke={color}
              strokeOpacity={0.35}
              strokeWidth={1}
              strokeDasharray="1 2"
            />
          )}
          <text
            x={x}
            y={railMid + tickUp + 11 + tierOffset}
            fill="var(--muted, #9ca3af)"
            fontSize={8.5}
            textAnchor="middle"
            style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}
          >
            {shortLabel}
          </text>
          <text
            x={x}
            y={railMid + tickUp + 23 + tierOffset}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={12}
            fontWeight={700}
            textAnchor="middle"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            <tspan>{priceStr}</tspan>
            {pctColor && (
              <tspan dx={6} fill={pctColor} fontSize={10} fontWeight={600}>
                {pctStr}
              </tspan>
            )}
          </text>
        </>
      )}
    </g>
  );
}
