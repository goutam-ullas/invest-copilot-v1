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

import React from "react";

export type TargetStripProps = {
  currentPrice?: number | null;
  bearPrice?: number | null;
  /** Dawo's base-case target. */
  basePrice?: number | null;
  /** Sell-side consensus target. */
  consensusPrice?: number | null;
  /** Street-high target. */
  streetHighPrice?: number | null;
  /** View color — base-case marker uses this tone. */
  viewColor?: string;
  /** Override width. Defaults to 100% of parent via SVG viewBox. */
  width?: number;
  height?: number;
};

// Geometry — the spine sits below the hero mid-split. Width defaults to
// a wide rail so markers breathe on desktop; viewBox scales to the
// container so the strip stretches full-width.
const DEFAULT_W = 720;
const DEFAULT_H = 78;
const RAIL_Y = 42;
const RAIL_H = 4;
const SIDE_PAD = 36;
const LABEL_COLLISION_PX = 72; // labels are wider at this scale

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
};

export function TargetStrip(props: TargetStripProps) {
  const {
    currentPrice,
    bearPrice,
    basePrice,
    consensusPrice,
    streetHighPrice,
    viewColor = "var(--tone-warn, #fbbf24)",
    width = DEFAULT_W,
    height = DEFAULT_H,
  } = props;

  const pricePoints = [bearPrice, currentPrice, basePrice, consensusPrice, streetHighPrice]
    .filter((p): p is number => typeof p === "number" && Number.isFinite(p));
  if (pricePoints.length < 2) return null;

  const minP = Math.min(...pricePoints) * 0.97;
  const maxP = Math.max(...pricePoints) * 1.03;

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

  const positions = markers.map((m) => priceToX(m.price, minP, maxP, width));

  // Multi-pass collision flip
  for (let pass = 0; pass < 3; pass++) {
    let flipped = false;
    for (let i = 1; i < markers.length; i++) {
      const myAbove = markers[i].above ?? true;
      for (let j = 0; j < i; j++) {
        const theirAbove = markers[j].above ?? true;
        if (
          myAbove === theirAbove &&
          Math.abs(positions[i] - positions[j]) < LABEL_COLLISION_PX
        ) {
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
      width="100%"
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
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
  const railMid = RAIL_Y + RAIL_H / 2;
  const tickUp = style === "current" ? 13 : style === "target" ? 10 : 7;
  const tickDown = style === "current" ? 13 : 0;
  const shortLabel = label.toUpperCase();

  return (
    <g>
      <title>{`${label}: $${price.toFixed(2)}`}</title>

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
          <text
            x={x}
            y={railMid - tickUp - 17}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={12}
            fontWeight={700}
            textAnchor="middle"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            ${price >= 100 ? price.toFixed(0) : price.toFixed(2)}
          </text>
          <text
            x={x}
            y={railMid - tickUp - 5}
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
          <text
            x={x}
            y={railMid + tickUp + 11}
            fill="var(--muted, #9ca3af)"
            fontSize={8.5}
            textAnchor="middle"
            style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}
          >
            {shortLabel}
          </text>
          <text
            x={x}
            y={railMid + tickUp + 23}
            fill={style === "current" ? "var(--text, #e8eaed)" : color}
            fontSize={12}
            fontWeight={700}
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
