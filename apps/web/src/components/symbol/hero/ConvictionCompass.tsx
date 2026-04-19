"use client";

/**
 * ConvictionCompass (v2) — Phase 7 signature visual for the per-symbol hero.
 *
 * V1 tried to pack 6 signals onto one shape (ring color, ring thickness,
 * arrow length, arrow angle, 3 dot styles, divergence arc). The eye
 * couldn't parse them all — dots collided with arrowheads, arrow-angle
 * encoding required a reading guide, and the target positions were
 * more legible on a horizontal strip than as dots around a ring.
 *
 * V2 keeps the two signals the ring does well and moves the target-
 * position comparison to an explicit horizontal strip below:
 *
 *   1. Outer ring color     = view (POSITIVE green / NEUTRAL amber /
 *                             NEGATIVE red)
 *   2. Outer ring thickness = scorecard vote margin (thin = ambivalent,
 *                             thick = unanimous)
 *   3. Center text          = big upside% to base target + variant
 *                             perception teaser (optional, click to
 *                             expand)
 *
 *   + Target Strip below:
 *       Bear — Current — Base (Dawo) — Consensus — Street high
 *       on a single horizontal rail with a red→green gradient. Each
 *       value gets a labeled marker; current price is emphasized.
 *
 * Graceful degradation: any missing price point hides its marker but
 * keeps the rest. When Dawo target is null (safety-gated DCF), the
 * base marker drops and the center text says "— to base target".
 *
 * Pure SVG, no chart library.
 */

import React from "react";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export type ConvictionCompassProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  scorecard?: {
    valuation?: number | null;
    quality?: number | null;
    momentum?: number | null;
    consensus?: number | null;
    risk?: number | null;
    optionality?: number | null;
  } | null;

  /** Upside % to base target, e.g. 14 for +14%. */
  upsidePct?: number | null;

  /** Optional variant perception teaser (first ~90 chars shown). */
  variantPerception?: string | null;

  /** Click handler for the "Read full" link on the variant teaser. */
  onReadFull?: () => void;

  /** Raw prices for the target strip. All optional; missing = no marker. */
  currentPrice?: number | null;
  bearPrice?: number | null;
  basePrice?: number | null; // Dawo target_base
  consensusPrice?: number | null; // sell_side_pt
  streetHighPrice?: number | null; // sell_side_pt_high
};

// ---------------------------------------------------------------------------
// Geometry — tuned so the compass feels like a precise instrument, not a
// dominant graphic. Ring + strip together fit in a ~260px-wide column.
// ---------------------------------------------------------------------------

const RING_SIZE = 150;
const RING_CENTER = RING_SIZE / 2;
const RING_OUTER_R = 62;
const RING_STROKE_MIN = 4;
const RING_STROKE_MAX = 10;

const STRIP_W = 260;
const STRIP_H = 72;
const STRIP_RAIL_Y = 40; // vertical center of the horizontal rail within STRIP_H
const STRIP_RAIL_H = 4;
const STRIP_SIDE_PAD = 18;
/** Minimum center-to-center spacing between labels on the same row (label width ≈ 40px). */
const LABEL_COLLISION_PX = 44;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Map view → ring color. Fixes the v1 bug where NEUTRAL fell through to --accent (blue). */
function ringColor(view?: string | null): string {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good, #4ade80)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)"; // NEUTRAL / HOLD / unknown → amber
}

/** Agreement score ∈ [0, 1] — fraction of scorecard dims pointing one direction. */
function voteMargin(scorecard: ConvictionCompassProps["scorecard"]): number {
  if (!scorecard) return 0.15;
  const dims = [
    scorecard.valuation,
    scorecard.quality,
    scorecard.momentum,
    scorecard.consensus,
    scorecard.risk,
    scorecard.optionality,
  ].filter((v): v is number => typeof v === "number");
  if (dims.length === 0) return 0.15;
  const bull = dims.filter((v) => v >= 55).length;
  const bear = dims.filter((v) => v <= 45).length;
  return Math.abs(bull - bear) / dims.length;
}

/** Compute the X position of a price on the target-strip rail. */
function priceToX(
  price: number,
  minPrice: number,
  maxPrice: number,
): number {
  const span = maxPrice - minPrice || 1;
  const frac = Math.max(0, Math.min(1, (price - minPrice) / span));
  return STRIP_SIDE_PAD + frac * (STRIP_W - 2 * STRIP_SIDE_PAD);
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function ConvictionCompass(props: ConvictionCompassProps) {
  const {
    view,
    scorecard,
    upsidePct,
    variantPerception,
    onReadFull,
    currentPrice,
    bearPrice,
    basePrice,
    consensusPrice,
    streetHighPrice,
  } = props;

  const color = ringColor(view);
  const margin = voteMargin(scorecard);
  const stroke = RING_STROKE_MIN + margin * (RING_STROKE_MAX - RING_STROKE_MIN);

  // Center upside label
  const upsideLabel =
    typeof upsidePct === "number" && Number.isFinite(upsidePct)
      ? `${upsidePct >= 0 ? "+" : ""}${Math.round(upsidePct)}%`
      : "—";

  // Variant-perception presence flag — controls whether the "→ Variant
  // perception" link appears under the center number. The full text
  // renders in the Thesis tab's VariantPerceptionBanner; showing a
  // truncated quote inside the ring always looked clumsy at any length.
  const hasVp = Boolean((variantPerception || "").trim());

  // Compute target-strip domain. Pad ±5% so markers don't sit on the edges.
  const pricePoints = [bearPrice, currentPrice, basePrice, consensusPrice, streetHighPrice]
    .filter((p): p is number => typeof p === "number" && Number.isFinite(p));
  const hasStrip = pricePoints.length >= 2;
  const minP = hasStrip ? Math.min(...pricePoints) * 0.98 : 0;
  const maxP = hasStrip ? Math.max(...pricePoints) * 1.02 : 1;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 8,
      }}
    >
      {/* ------- Compass ring ------- */}
      <div style={{ position: "relative", width: RING_SIZE, height: RING_SIZE }}>
        <svg
          width={RING_SIZE}
          height={RING_SIZE}
          viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`}
        >
          {/* Outer ring */}
          <circle
            cx={RING_CENTER}
            cy={RING_CENTER}
            r={RING_OUTER_R}
            fill="none"
            stroke={color}
            strokeWidth={stroke}
            strokeLinecap="round"
          />
        </svg>

        {/* Center text */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            padding: 14,
            textAlign: "center",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              fontSize: "1.55rem",
              fontWeight: 700,
              letterSpacing: "-0.02em",
              color,
              lineHeight: 1,
            }}
          >
            {upsideLabel}
          </div>
          <div
            style={{
              fontSize: "0.52rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              marginTop: 4,
            }}
          >
            to base target
          </div>
        </div>
      </div>

      {/* "Variant perception →" link sits BELOW the ring, not inside — keeps
          the ring pristine and avoids the crowded-center look from v2.1. */}
      {hasVp && (
        <button
          onClick={onReadFull}
          style={{
            marginTop: 2,
            background: "transparent",
            border: `1px solid ${color}`,
            borderRadius: 999,
            padding: "3px 10px",
            fontSize: "0.58rem",
            fontWeight: 600,
            letterSpacing: "0.04em",
            textTransform: "uppercase",
            color,
            cursor: onReadFull ? "pointer" : "default",
            pointerEvents: onReadFull ? "auto" : "none",
            opacity: 0.9,
            fontFamily: "inherit",
          }}
          disabled={!onReadFull}
        >
          Variant perception →
        </button>
      )}

      {/* ------- Target Strip ------- */}
      {hasStrip ? (
        <TargetStrip
          currentPrice={currentPrice}
          bearPrice={bearPrice}
          basePrice={basePrice}
          consensusPrice={consensusPrice}
          streetHighPrice={streetHighPrice}
          minP={minP}
          maxP={maxP}
          viewColor={color}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Target Strip — horizontal rail with labeled markers
// ---------------------------------------------------------------------------

type TargetStripProps = {
  currentPrice?: number | null;
  bearPrice?: number | null;
  basePrice?: number | null;
  consensusPrice?: number | null;
  streetHighPrice?: number | null;
  minP: number;
  maxP: number;
  viewColor: string;
};

function TargetStrip(props: TargetStripProps) {
  const {
    currentPrice,
    bearPrice,
    basePrice,
    consensusPrice,
    streetHighPrice,
    minP,
    maxP,
    viewColor,
  } = props;

  // Anchor markers: each has a price, a short label, and a render style.
  // Order matters for overlap resolution (later markers draw on top).
  type Marker = {
    key: string;
    price: number;
    label: string;
    color: string;
    style: "tick" | "target" | "current";
    above?: boolean; // label position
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
    });
  }
  if (typeof consensusPrice === "number") {
    markers.push({
      key: "consensus",
      price: consensusPrice,
      label: "Consensus",
      color: "var(--muted, #9ca3af)",
      style: "target",
      above: true,
    });
  }
  if (typeof streetHighPrice === "number") {
    markers.push({
      key: "street",
      price: streetHighPrice,
      label: "Street hi",
      color: "var(--muted, #9ca3af)",
      style: "tick",
      above: false,
    });
  }
  if (typeof basePrice === "number") {
    markers.push({
      key: "base",
      price: basePrice,
      label: "Base",
      color: viewColor,
      style: "target",
      above: true,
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
    });
  }

  // Label collision: if two markers within LABEL_COLLISION_PX share the same
  // side (both above or both below), flip the later one to the opposite side.
  // Label width ≈ 52px ("CONSENSUS" at 9px) so 56px threshold leaves a small
  // inter-label gap. Multi-pass flip to handle chains of collisions.
  const positions = markers.map((m) => priceToX(m.price, minP, maxP));
  for (let pass = 0; pass < 3; pass++) {
    let flipped = false;
    for (let i = 1; i < markers.length; i++) {
      const myAbove = markers[i].above ?? true;
      for (let j = 0; j < i; j++) {
        const theirAbove = markers[j].above ?? true;
        if (myAbove === theirAbove && Math.abs(positions[i] - positions[j]) < LABEL_COLLISION_PX) {
          markers[i].above = !theirAbove;
          flipped = true;
          break;
        }
      }
    }
    if (!flipped) break;
  }

  return (
    <svg
      width={STRIP_W}
      height={STRIP_H}
      viewBox={`0 0 ${STRIP_W} ${STRIP_H}`}
      style={{ overflow: "visible" }}
    >
      <defs>
        <linearGradient id="target-strip-gradient" x1="0" x2="1" y1="0" y2="0">
          <stop offset="0%" stopColor="var(--tone-bad, #f87171)" stopOpacity="0.5" />
          <stop offset="35%" stopColor="var(--tone-warn, #fbbf24)" stopOpacity="0.4" />
          <stop offset="65%" stopColor="var(--tone-warn, #fbbf24)" stopOpacity="0.4" />
          <stop offset="100%" stopColor="var(--tone-good, #4ade80)" stopOpacity="0.5" />
        </linearGradient>
      </defs>

      {/* Rail */}
      <rect
        x={STRIP_SIDE_PAD}
        y={STRIP_RAIL_Y}
        width={STRIP_W - 2 * STRIP_SIDE_PAD}
        height={STRIP_RAIL_H}
        fill="url(#target-strip-gradient)"
        rx={STRIP_RAIL_H / 2}
      />

      {/* Markers */}
      {markers.map((m, i) => (
        <TargetMarker
          key={m.key}
          x={positions[i]}
          price={m.price}
          label={m.label}
          color={m.color}
          style={m.style}
          above={m.above ?? true}
        />
      ))}
    </svg>
  );
}

function TargetMarker({
  x,
  price,
  label,
  color,
  style,
  above,
}: {
  x: number;
  price: number;
  label: string;
  color: string;
  style: "tick" | "target" | "current";
  above: boolean;
}) {
  const railMid = STRIP_RAIL_Y + STRIP_RAIL_H / 2;

  // Shorter labels for the dense case. "CONSENSUS" → "CONS.", "STREET HI" → "STR."
  // Trade information density for legibility — full name appears on hover.
  const shortLabel = label
    .toUpperCase()
    .replace("CONSENSUS", "CONS.")
    .replace("STREET HI", "STR.");

  // Tick visuals — current = tallest, target = medium triangle, tick = small line
  const tickUp = style === "current" ? 12 : style === "target" ? 9 : 6;
  const tickDown = style === "current" ? 12 : 0;

  return (
    <g>
      <title>{label}: ${price.toFixed(2)}</title>

      {/* Tick line / marker shape */}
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
          <circle cx={x} cy={railMid} r={4.5} fill={color} stroke="var(--bg, #0a0b0d)" strokeWidth={1.5} />
        </>
      ) : style === "target" ? (
        <>
          {/* Triangle pointing down to the rail */}
          <polygon
            points={`${x - 5},${railMid - tickUp - 2} ${x + 5},${railMid - tickUp - 2} ${x},${railMid - 2}`}
            fill={color}
          />
        </>
      ) : (
        // Simple tick
        <line
          x1={x}
          y1={railMid - tickUp}
          x2={x}
          y2={railMid + tickUp - 2}
          stroke={color}
          strokeWidth={2}
        />
      )}

      {/* Label row 1: price (prominent) */}
      {above ? (
        <>
          <text
            x={x}
            y={railMid - tickUp - 16}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={11}
            fontWeight={600}
            textAnchor="middle"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            ${price >= 100 ? price.toFixed(0) : price.toFixed(2)}
          </text>
          <text
            x={x}
            y={railMid - tickUp - 5}
            fill="var(--muted, #9ca3af)"
            fontSize={8}
            textAnchor="middle"
            style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}
          >
            {shortLabel}
          </text>
        </>
      ) : (
        <>
          <text
            x={x}
            y={railMid + tickUp + 10}
            fill="var(--muted, #9ca3af)"
            fontSize={8}
            textAnchor="middle"
            style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}
          >
            {shortLabel}
          </text>
          <text
            x={x}
            y={railMid + tickUp + 21}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={11}
            fontWeight={600}
            textAnchor="middle"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            ${price >= 100 ? price.toFixed(0) : price.toFixed(2)}
          </text>
        </>
      )}
    </g>
  );
}
