"use client";

/**
 * ConvictionCompass — Phase 7 signature visual for the per-symbol hero.
 *
 * Answers "is this lopsided enough to act on?" at a glance by combining
 * four orthogonal signals on one 240×240 px SVG:
 *
 *  1. Outer ring color       = view (POSITIVE/NEUTRAL/NEGATIVE)
 *  2. Outer ring thickness   = scorecard vote margin (thin = ambivalent,
 *                              thick = unanimous)
 *  3. Inner arrow length     = |upside_pct|, clamped + mapped [20,120]px
 *     Inner arrow angle      = atan(upside/downside) from 12 o'clock
 *                              (straight up = symmetric R/R, right = upside-heavy,
 *                               left-down = downside-heavy)
 *  4. Three dots on the ring = Dawo / Consensus / Street positions
 *                              (spread = variant perception magnitude)
 *
 * Reads every Phase 5.5/6.1 field the frontend cares about. Degrades
 * gracefully: missing Dawo target → arrow is hidden, only Consensus +
 * Street dots render; missing all three → ring renders alone with a
 * muted "insufficient data" label.
 *
 * Pure SVG, no chart library. ~150 LOC including types + geometry.
 */

import React from "react";
import { viewColor } from "@/lib/signals";

// ---------------------------------------------------------------------------
// Geometry constants (tunable)
// ---------------------------------------------------------------------------

const SIZE = 240; // Total SVG width/height
const CENTER = SIZE / 2;
const OUTER_R = 100; // Outer ring radius
const RING_STROKE_MIN = 4; // Thinnest ring (ambivalent scorecard)
const RING_STROKE_MAX = 14; // Thickest ring (unanimous scorecard)
const ARROW_MIN = 20; // Shortest arrow (low upside)
const ARROW_MAX = 120; // Longest arrow (high upside)
const DOT_RADIUS = 8; // Dawo / Consensus / Street markers

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export type ConvictionCompassProps = {
  /** Lead Analyst view — drives ring color. */
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;

  /** Scorecard (0-100 per dim) — vote margin drives ring thickness. */
  scorecard?: {
    valuation?: number | null;
    quality?: number | null;
    momentum?: number | null;
    consensus?: number | null;
    risk?: number | null;
    optionality?: number | null;
  } | null;

  /** Upside-to-base-target, as a percent (e.g., 15 for +15%). */
  upsidePct?: number | null;
  /** Downside-to-bear, as a positive percent (e.g., 12 for -12% downside). */
  downsidePct?: number | null;

  /** Phase 5.5a — 1–3 sentence variant perception. First ~80 chars teased in center. */
  variantPerception?: string | null;

  /** Implied upsides (%) for each position — drives dot angles. */
  consensusUpsidePct?: number | null;
  streetUpsidePct?: number | null;

  /** Click handler for the "Read full" link in center. */
  onReadFull?: () => void;
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Map an upside % (−100..+200) to an angle around the ring (degrees from 12 o'clock).
 *  Position at the ring based on directional upside:
 *    +100% → 90° (3 o'clock)
 *    0%    → 0°  (12 o'clock)
 *    −50%  → −90° (9 o'clock)
 *  Clamped so extreme values don't alias.
 */
function upsideToAngleDeg(upsidePct: number): number {
  const clamped = Math.max(-60, Math.min(100, upsidePct));
  // Linear map: −60 → −90°, 100 → 90°
  return ((clamped + 60) / 160) * 180 - 90;
}

/** Convert polar (angle from 12 o'clock, radius) to {x, y} SVG coords (origin at top-left). */
function polarToXY(angleDeg: number, radius: number): { x: number; y: number } {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return {
    x: CENTER + radius * Math.cos(rad),
    y: CENTER + radius * Math.sin(rad),
  };
}

/** Compute scorecard vote margin: count dims ≥55 (bull votes) vs ≤45 (bear).
 *  Returns a 0..1 "agreement" score that maps to ring thickness. */
function computeVoteMargin(scorecard: ConvictionCompassProps["scorecard"]): number {
  if (!scorecard) return 0.2;
  const dims = [
    scorecard.valuation,
    scorecard.quality,
    scorecard.momentum,
    scorecard.consensus,
    scorecard.risk,
    scorecard.optionality,
  ].filter((v): v is number => typeof v === "number");
  if (dims.length === 0) return 0.2;
  const bull = dims.filter((v) => v >= 55).length;
  const bear = dims.filter((v) => v <= 45).length;
  // Agreement = |bull − bear| / total. Unanimous = 1.0, ambivalent = 0.
  return Math.abs(bull - bear) / dims.length;
}

/** Derive the Dawo-dot angle from its upside. */
function dotAngle(upsidePct: number | null | undefined): number | null {
  if (typeof upsidePct !== "number" || !Number.isFinite(upsidePct)) return null;
  return upsideToAngleDeg(upsidePct);
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function ConvictionCompass(props: ConvictionCompassProps) {
  const {
    view,
    scorecard,
    upsidePct,
    downsidePct,
    variantPerception,
    consensusUpsidePct,
    streetUpsidePct,
    onReadFull,
  } = props;

  const ringColor = viewColor(String(view || "NEUTRAL"));
  const voteMargin = computeVoteMargin(scorecard);
  const ringStroke = RING_STROKE_MIN + voteMargin * (RING_STROKE_MAX - RING_STROKE_MIN);

  // Dots — up to 3 with varying styles.
  const dawoDeg = dotAngle(upsidePct);
  const consensusDeg = dotAngle(consensusUpsidePct);
  const streetDeg = dotAngle(streetUpsidePct);

  // Inner arrow geometry (only when we have both upside + downside).
  let arrow: { angle: number; length: number } | null = null;
  if (
    typeof upsidePct === "number" && Number.isFinite(upsidePct) &&
    typeof downsidePct === "number" && Number.isFinite(downsidePct) && downsidePct > 0
  ) {
    // Angle: atan(upside/downside) from 12 o'clock. Symmetric R/R → 45° NE.
    // upside = 0 → straight down, downside = 0 → straight up.
    const absUp = Math.abs(upsidePct);
    const angleFromVertical = (Math.atan2(absUp, downsidePct) * 180) / Math.PI;
    // If upside is negative (Dawo bearish), flip the arrow to the left half.
    const angle = upsidePct >= 0 ? angleFromVertical : -angleFromVertical;
    // Length: clamp |upside| to [0..100] → arrow [MIN..MAX].
    const normalized = Math.min(100, absUp) / 100;
    const length = ARROW_MIN + normalized * (ARROW_MAX - ARROW_MIN);
    arrow = { angle, length };
  }

  const hasAnyDot = dawoDeg !== null || consensusDeg !== null || streetDeg !== null;

  // Center-text teaser (first ~80 chars of variant_perception).
  const vp = (variantPerception || "").trim();
  const teaser = vp.length > 100 ? vp.slice(0, 97).trimEnd() + "…" : vp;

  // Highlighted arc between most-divergent pair of dots (variant perception magnitude).
  // Rendered as a secondary faint arc on the outer ring between the two dots whose
  // upsides differ most by >15 pp.
  let divergenceArc: { from: number; to: number } | null = null;
  const candidates: Array<{ label: string; deg: number; value: number }> = [];
  if (dawoDeg !== null && typeof upsidePct === "number") candidates.push({ label: "dawo", deg: dawoDeg, value: upsidePct });
  if (consensusDeg !== null && typeof consensusUpsidePct === "number") candidates.push({ label: "consensus", deg: consensusDeg, value: consensusUpsidePct });
  if (streetDeg !== null && typeof streetUpsidePct === "number") candidates.push({ label: "street", deg: streetDeg, value: streetUpsidePct });
  if (candidates.length >= 2) {
    let maxDelta = 0;
    for (let i = 0; i < candidates.length; i++) {
      for (let j = i + 1; j < candidates.length; j++) {
        const d = Math.abs(candidates[i].value - candidates[j].value);
        if (d > maxDelta) {
          maxDelta = d;
          if (d >= 15) {
            divergenceArc = { from: Math.min(candidates[i].deg, candidates[j].deg), to: Math.max(candidates[i].deg, candidates[j].deg) };
          }
        }
      }
    }
  }

  // Upside number for center (prefer Dawo, fall back to consensus).
  const centerUpside = typeof upsidePct === "number" ? upsidePct : consensusUpsidePct;
  const centerUpsideLabel = typeof centerUpside === "number"
    ? `${centerUpside >= 0 ? "+" : ""}${Math.round(centerUpside)}%`
    : "—";

  return (
    <div
      style={{
        position: "relative",
        width: SIZE,
        height: SIZE,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <svg
        width={SIZE}
        height={SIZE}
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        style={{ overflow: "visible" }}
      >
        {/* Backdrop halo (subtle, so the ring has depth). */}
        <circle
          cx={CENTER}
          cy={CENTER}
          r={OUTER_R + ringStroke / 2 + 6}
          fill={ringColor}
          opacity={0.06}
        />

        {/* Outer ring — colored by view, thickness from scorecard margin. */}
        <circle
          cx={CENTER}
          cy={CENTER}
          r={OUTER_R}
          fill="none"
          stroke={ringColor}
          strokeWidth={ringStroke}
          strokeLinecap="round"
          opacity={0.85}
        />

        {/* Divergence arc (variant perception magnitude), only when dots spread >15pp. */}
        {divergenceArc && (
          <DivergenceArc
            fromDeg={divergenceArc.from}
            toDeg={divergenceArc.to}
            color={ringColor}
          />
        )}

        {/* Inner arrow (R/R + upside magnitude), hidden when Dawo has no target. */}
        {arrow && (
          <g>
            <line
              x1={CENTER}
              y1={CENTER}
              x2={polarToXY(arrow.angle, arrow.length).x}
              y2={polarToXY(arrow.angle, arrow.length).y}
              stroke={ringColor}
              strokeWidth={3}
              strokeLinecap="round"
            />
            {/* Arrowhead */}
            <circle
              cx={polarToXY(arrow.angle, arrow.length).x}
              cy={polarToXY(arrow.angle, arrow.length).y}
              r={5}
              fill={ringColor}
            />
          </g>
        )}

        {/* Dots on the ring: Dawo (solid), Consensus (outlined), Street (dotted-outline). */}
        {dawoDeg !== null && (
          <CompassDot deg={dawoDeg} color={ringColor} style="solid" />
        )}
        {consensusDeg !== null && (
          <CompassDot deg={consensusDeg} color="var(--muted)" style="outlined" />
        )}
        {streetDeg !== null && (
          <CompassDot deg={streetDeg} color="var(--muted)" style="dotted" />
        )}
      </svg>

      {/* Center text — absolute positioned inside the SVG parent. */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          pointerEvents: "none",
          padding: 24,
        }}
      >
        <div
          style={{
            fontSize: "2.1rem",
            fontWeight: 700,
            letterSpacing: "-0.02em",
            color: ringColor,
            lineHeight: 1,
          }}
        >
          {centerUpsideLabel}
        </div>
        <div
          style={{
            fontSize: "0.64rem",
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            color: "var(--muted)",
            marginTop: 4,
          }}
        >
          to base target
        </div>

        {teaser && (
          <div
            style={{
              marginTop: 10,
              fontSize: "0.7rem",
              color: "var(--text)",
              opacity: 0.85,
              textAlign: "center",
              lineHeight: 1.25,
              maxWidth: 160,
              pointerEvents: "auto",
              cursor: onReadFull ? "pointer" : "default",
            }}
            onClick={onReadFull}
            title={onReadFull ? "Read full variant perception" : undefined}
          >
            “{teaser}”
            {onReadFull && vp.length > teaser.length && (
              <span style={{ display: "block", marginTop: 3, fontSize: "0.6rem", color: "var(--accent-text)" }}>
                Read full →
              </span>
            )}
          </div>
        )}

        {!hasAnyDot && !arrow && (
          <div
            style={{
              marginTop: 10,
              fontSize: "0.62rem",
              color: "var(--muted)",
              fontStyle: "italic",
            }}
          >
            insufficient data
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Helpers (SVG sub-components)
// ---------------------------------------------------------------------------

function CompassDot({
  deg,
  color,
  style,
}: {
  deg: number;
  color: string;
  style: "solid" | "outlined" | "dotted";
}) {
  const { x, y } = polarToXY(deg, OUTER_R);
  if (style === "solid") {
    return <circle cx={x} cy={y} r={DOT_RADIUS} fill={color} stroke="var(--bg)" strokeWidth={2} />;
  }
  if (style === "outlined") {
    return <circle cx={x} cy={y} r={DOT_RADIUS - 1} fill="var(--bg)" stroke={color} strokeWidth={2.5} />;
  }
  // dotted
  return (
    <circle
      cx={x}
      cy={y}
      r={DOT_RADIUS - 1}
      fill="var(--bg)"
      stroke={color}
      strokeWidth={2}
      strokeDasharray="2 2"
    />
  );
}

/** Render a faint highlighted arc on the outer ring between two angles to convey
 *  "these positions diverge meaningfully". Degrees are in the same 12-o'clock
 *  coordinate system as the rest of the compass. */
function DivergenceArc({
  fromDeg,
  toDeg,
  color,
}: {
  fromDeg: number;
  toDeg: number;
  color: string;
}) {
  // Path along the outer ring from fromDeg → toDeg.
  const start = polarToXY(fromDeg, OUTER_R);
  const end = polarToXY(toDeg, OUTER_R);
  const large = Math.abs(toDeg - fromDeg) > 180 ? 1 : 0;
  return (
    <path
      d={`M ${start.x} ${start.y} A ${OUTER_R} ${OUTER_R} 0 ${large} 1 ${end.x} ${end.y}`}
      fill="none"
      stroke={color}
      strokeWidth={2}
      strokeDasharray="4 4"
      opacity={0.5}
    />
  );
}
