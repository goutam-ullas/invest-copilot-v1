"use client";

/**
 * DawoCallCard — Dawo's view on a stock, compact.
 *
 *   1. Header: "DAWO'S CALL" · "View thesis ▸"
 *   2. Body:   [UNDERVALUED] [conv bar]
 *              12-mo $281.55  +26.6% vs current
 *              Bear $159  Base $282  Bull $381  ●Now $222  (mini rail)
 *
 * Methodology + "Tests in Nd" chips removed (low signal, surfaced in
 * the deeper Valuation / Catalysts tabs). View thesis link moved into
 * the card header to reclaim the footer row.
 */

import React from "react";
import { ViewGauge } from "./ViewGauge";
import { HeroCard } from "./HeroCard";

export type DawoCallCardProps = {
  symbol: string;
  view?: string | null;
  conviction?: number | null;
  currentPrice?: number | null;
  baseTargetPrice?: number | null;
  bearPrice?: number | null;
  bullPrice?: number | null;
  upsidePct?: number | null;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "UNDERVALUED" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "OVERVALUED" };
  return { color: "var(--tone-warn, #fbbf24)", label: "FAIR VALUE" };
}

// ── Compact scenario rail — Bear / Base / Bull / Now ──
// Single-line layout: price labels SIT ON the rail (no separate text
// labels), with a small tone-colored dot at each marker. Now is a
// vertical pin + circle so it visually anchors. Avoids the BEAR/BULL
// label overlap that plagued the prior 2-row layout.
function DawoScenarioRail({
  bearPrice,
  basePrice,
  bullPrice,
  currentPrice,
  viewColor,
}: {
  bearPrice?: number | null;
  basePrice?: number | null;
  bullPrice?: number | null;
  currentPrice?: number | null;
  viewColor: string;
}) {
  const W = 360;
  const H = 36;
  const padX = 20;
  const railY = 18;
  const points = [bearPrice, basePrice, bullPrice, currentPrice].filter(
    (v): v is number => typeof v === "number" && Number.isFinite(v),
  );
  if (points.length < 2) return null;
  const minP = Math.min(...points) * 0.97;
  const maxP = Math.max(...points) * 1.03;
  const x = (p: number) => padX + ((p - minP) / (maxP - minP || 1)) * (W - 2 * padX);

  type M = {
    key: "bear" | "base" | "bull" | "now";
    price: number | null | undefined;
    label: string;
    color: string;
  };
  const markers: M[] = [
    { key: "bear", price: bearPrice, label: "Bear", color: "var(--tone-bad, #f87171)" },
    { key: "base", price: basePrice, label: "Base", color: viewColor },
    { key: "bull", price: bullPrice, label: "Bull", color: "var(--tone-good, #4ade80)" },
    { key: "now", price: currentPrice, label: "Now", color: "var(--text)" },
  ];

  // Sort by x so adjacent labels can be detected for above/below stagger.
  const placed = markers
    .filter((m): m is M & { price: number } => typeof m.price === "number")
    .map((m) => ({ ...m, cx: x(m.price) }))
    .sort((a, b) => a.cx - b.cx);
  // Alternate label vertical position to minimize collisions: even idx
  // above, odd idx below.
  const placedWithSide = placed.map((m, i) => ({ ...m, above: i % 2 === 0 }));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        height={H}
        preserveAspectRatio="none"
        style={{ display: "block" }}
      >
        {/* Rail */}
        <line
          x1={padX}
          y1={railY}
          x2={W - padX}
          y2={railY}
          stroke="rgba(255,255,255,0.16)"
          strokeWidth={1}
          strokeLinecap="round"
        />
        {placedWithSide.map((m) => {
          if (m.key === "now") {
            return (
              <g key={m.key}>
                <line x1={m.cx} y1={railY - 6} x2={m.cx} y2={railY + 6} stroke={m.color} strokeWidth={2} />
                <circle cx={m.cx} cy={railY} r={3.5} fill={m.color} stroke="var(--bg, #0a0b0d)" strokeWidth={1} />
              </g>
            );
          }
          return (
            <circle key={m.key} cx={m.cx} cy={railY} r={3} fill={m.color} stroke="var(--bg, #0a0b0d)" strokeWidth={1} />
          );
        })}
      </svg>
      {/* Labels row: tone-colored mini cluster per marker, name + price
          inline. Wraps via flex when narrow. */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          marginTop: 4,
          flexWrap: "wrap",
          gap: 4,
        }}
      >
        {placed.map((m) => (
          <span
            key={m.key}
            style={{
              display: "inline-flex",
              alignItems: "baseline",
              gap: 4,
              fontSize: "0.66rem",
              fontVariantNumeric: "tabular-nums",
              whiteSpace: "nowrap",
            }}
          >
            <span
              style={{
                color: m.color,
                fontWeight: 700,
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                fontSize: "0.58rem",
              }}
            >
              {m.label}
            </span>
            <span
              style={{
                color: m.key === "now" ? "var(--text)" : "var(--muted)",
                fontWeight: 600,
              }}
            >
              ${m.price >= 100 ? Math.round(m.price) : m.price.toFixed(2)}
            </span>
          </span>
        ))}
      </div>
    </div>
  );
}

export function DawoCallCard(props: DawoCallCardProps) {
  const { symbol, view, conviction, currentPrice, baseTargetPrice, bearPrice, bullPrice, upsidePct } = props;

  const tone = viewTone(view);
  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  return (
    <HeroCard
      title="Dawo's call"
      accent="dawo"
      headerLink={{ label: "View thesis", href: `#symbol/${symbol.toUpperCase()}/thesis` }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
        {/* Row 1 — verdict + conviction */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            style={{
              display: "inline-flex",
              padding: "2px 8px",
              borderRadius: 4,
              background: `${tone.color}18`,
              border: `1px solid ${tone.color}50`,
              color: tone.color,
              fontSize: "0.7rem",
              fontWeight: 800,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
              whiteSpace: "nowrap",
            }}
          >
            {tone.label}
          </span>
          {typeof conviction === "number" && conviction > 0 && (
            <ViewGauge view={view} conviction={conviction} variant="bar" size={100} />
          )}
        </div>

        {/* Row 2 — 12-mo target line */}
        <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
          <span
            style={{
              fontSize: "0.58rem",
              fontWeight: 700,
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}
          >
            12-mo target
          </span>
          <span
            style={{
              fontSize: "1.05rem",
              fontWeight: 700,
              color: "var(--text)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {typeof baseTargetPrice === "number" ? `$${baseTargetPrice.toFixed(2)}` : "—"}
          </span>
          {hasUpside && (
            <span style={{ fontSize: "0.78rem", fontWeight: 700, color: upsideColor, fontVariantNumeric: "tabular-nums" }}>
              {upsidePct! >= 0 ? "+" : ""}
              {upsidePct!.toFixed(1)}%
            </span>
          )}
        </div>

        {/* Row 3 — scenario rail */}
        <DawoScenarioRail
          bearPrice={bearPrice}
          basePrice={baseTargetPrice}
          bullPrice={bullPrice}
          currentPrice={currentPrice}
          viewColor={tone.color}
        />
      </div>
    </HeroCard>
  );
}
