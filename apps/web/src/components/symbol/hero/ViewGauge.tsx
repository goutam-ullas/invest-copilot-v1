"use client";

/**
 * ViewGauge — compact semicircular conviction gauge.
 *
 * Replaces the retired ConvictionCompass ring. Fills 0→100 on a
 * 180° arc colored by view tone (POSITIVE green / NEUTRAL amber /
 * NEGATIVE red). Sits next to the view badge in the Phase 7.1
 * ViewPanel — a single small visual accent rather than a dominant
 * graphic.
 *
 * Pure SVG, ~120×68 px.
 */

import React from "react";

export type ViewGaugeProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  /** 0–100; null / out-of-range renders the arc at 0 and the label as "—". */
  conviction?: number | null;
  /** Label override (default: Low / Moderate / High auto-band). */
  bandOverride?: string | null;
  size?: number;
};

const DEFAULT_SIZE = 120;
const STROKE = 9;

function gaugeColor(view?: string | null): string {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good, #4ade80)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)";
}

function bandLabel(conv: number): string {
  if (conv >= 70) return "High conviction";
  if (conv >= 50) return "Moderate conviction";
  return "Low conviction";
}

/** Describe a 180° arc from the left-bottom to the right-bottom of a semicircle. */
function describeArc(cx: number, cy: number, r: number, fraction: number): string {
  const clamped = Math.max(0, Math.min(1, fraction));
  const startAngle = Math.PI; // 180° — leftmost point
  const endAngle = Math.PI - clamped * Math.PI; // sweeps rightward along the top
  const startX = cx + r * Math.cos(startAngle);
  const startY = cy + r * Math.sin(startAngle);
  const endX = cx + r * Math.cos(endAngle);
  const endY = cy + r * Math.sin(endAngle);
  const largeArc = 0; // always < 180° in absolute terms
  const sweep = 1; // clockwise
  return `M ${startX} ${startY} A ${r} ${r} 0 ${largeArc} ${sweep} ${endX} ${endY}`;
}

export function ViewGauge({ view, conviction, bandOverride, size = DEFAULT_SIZE }: ViewGaugeProps) {
  const color = gaugeColor(view);
  const hasConv = typeof conviction === "number" && Number.isFinite(conviction);
  const clamped = hasConv ? Math.max(0, Math.min(100, conviction)) : 0;
  const fraction = clamped / 100;

  const width = size;
  const height = size * 0.62; // slightly more than half so the number has room
  const cx = width / 2;
  const cy = size * 0.52; // center of the semicircle just above the baseline
  const r = (size - STROKE) / 2 - 2;

  const trackPath = describeArc(cx, cy, r, 1);
  const fillPath = describeArc(cx, cy, r, fraction);

  const band = bandOverride ?? (hasConv ? bandLabel(clamped) : "—");

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 2,
        minWidth: width,
      }}
    >
      <div style={{ position: "relative", width, height }}>
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
          {/* Track */}
          <path
            d={trackPath}
            fill="none"
            stroke="var(--border, rgba(255,255,255,0.12))"
            strokeWidth={STROKE}
            strokeLinecap="round"
          />
          {/* Fill */}
          {hasConv && (
            <path
              d={fillPath}
              fill="none"
              stroke={color}
              strokeWidth={STROKE}
              strokeLinecap="round"
            />
          )}
        </svg>

        {/* Number overlay — sits inside the arc */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "flex-end",
            justifyContent: "center",
            paddingBottom: 2,
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              fontSize: "1.35rem",
              fontWeight: 800,
              color: hasConv ? color : "var(--muted)",
              lineHeight: 1,
              letterSpacing: "-0.02em",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {hasConv ? Math.round(clamped) : "—"}
          </div>
        </div>
      </div>

      <div
        style={{
          fontSize: "0.62rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          fontWeight: 600,
        }}
      >
        {band}
      </div>
    </div>
  );
}
