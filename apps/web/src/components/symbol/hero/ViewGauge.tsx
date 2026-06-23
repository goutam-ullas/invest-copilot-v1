"use client";

/**
 * ViewGauge — compact conviction gauge.
 *
 * Phase 7.7 — supports two variants:
 *
 *   `variant="bar"` (default, new compact layout): a 4px-tall horizontal
 *       progress bar with the numeric value on the right. Scans in a
 *       single horizontal glance; takes ~170×14 px total. Preferred in
 *       the ViewPanel hero so the layout doesn't get dominated by a
 *       large semicircle SVG.
 *
 *   `variant="arc"` (legacy): the 180° semicircle arc previously used
 *       in ViewPanel. Kept for backward compat; no longer the default.
 *
 * Band color follows the view tone (POSITIVE green / NEUTRAL amber /
 * NEGATIVE red) and the conviction band label (Low / Moderate / High)
 * is rendered below the gauge in both variants.
 *
 * Pure SVG/CSS, no dependencies.
 */

import React from "react";

export type ViewGaugeProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  /** 0–100; null / out-of-range renders the gauge at 0 and the label as "—". */
  conviction?: number | null;
  /** Label override (default: Low / Moderate / High auto-band). */
  bandOverride?: string | null;
  /** Visual form. Defaults to the new compact bar. */
  variant?: "bar" | "arc";
  /** Arc variant: diameter in px. Bar variant: total width. */
  size?: number;
};

const DEFAULT_ARC_SIZE = 120;
const DEFAULT_BAR_WIDTH = 160;
const ARC_STROKE = 9;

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
  const largeArc = 0;
  const sweep = 1;
  return `M ${startX} ${startY} A ${r} ${r} 0 ${largeArc} ${sweep} ${endX} ${endY}`;
}

export function ViewGauge({
  view,
  conviction,
  bandOverride,
  variant = "bar",
  size,
}: ViewGaugeProps) {
  const color = gaugeColor(view);
  const hasConv = typeof conviction === "number" && Number.isFinite(conviction);
  const clamped = hasConv ? Math.max(0, Math.min(100, conviction as number)) : 0;
  const band = bandOverride ?? (hasConv ? bandLabel(clamped) : "—");

  // ----------------------------------------------------------------
  // Bar variant — the new compact default
  // ----------------------------------------------------------------
  if (variant === "bar") {
    const totalWidth = size ?? DEFAULT_BAR_WIDTH;
    const valueWidth = 34; // reserves space for "100"
    const barWidth = totalWidth - valueWidth - 8; // 8 = gap between bar and number

    return (
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "flex-end",
          gap: 3,
          minWidth: totalWidth,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            width: totalWidth,
          }}
        >
          <div
            style={{
              position: "relative",
              width: barWidth,
              height: 6,
              borderRadius: 999,
              background: "var(--border, rgba(255,255,255,0.12))",
              overflow: "hidden",
            }}
          >
            {hasConv && (
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  width: `${clamped}%`,
                  background: color,
                  borderRadius: 999,
                  transition: "width 320ms ease-out",
                }}
              />
            )}
          </div>
          <div
            className="rd-num"
            style={{
              width: valueWidth,
              textAlign: "right",
              fontSize: "1rem",
              fontWeight: 700,
              color: hasConv ? color : "var(--muted)",
              lineHeight: 1,
              letterSpacing: "-0.01em",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {hasConv ? Math.round(clamped) : "—"}
          </div>
        </div>
        <div
          style={{
            fontSize: "0.58rem",
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
            fontWeight: 600,
          }}
        >
          {band}
        </div>
      </div>
    );
  }

  // ----------------------------------------------------------------
  // Arc variant — legacy semicircle
  // ----------------------------------------------------------------
  const width = size ?? DEFAULT_ARC_SIZE;
  const height = width * 0.62;
  const cx = width / 2;
  const cy = width * 0.52;
  const r = (width - ARC_STROKE) / 2 - 2;
  const fraction = clamped / 100;

  const trackPath = describeArc(cx, cy, r, 1);
  const fillPath = describeArc(cx, cy, r, fraction);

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
          <path
            d={trackPath}
            fill="none"
            stroke="var(--border, rgba(255,255,255,0.12))"
            strokeWidth={ARC_STROKE}
            strokeLinecap="round"
          />
          {hasConv && (
            <path
              d={fillPath}
              fill="none"
              stroke={color}
              strokeWidth={ARC_STROKE}
              strokeLinecap="round"
            />
          )}
        </svg>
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
            className="rd-num"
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
