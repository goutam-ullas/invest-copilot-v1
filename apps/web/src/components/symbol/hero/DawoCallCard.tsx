"use client";

/**
 * DawoCallCard — Dawo's view on a stock, in a single self-contained card.
 *
 * Replaces the desktop ViewRibbon and the mobile ViewPanel. Mounts under
 * the hero price chart, side-by-side with StreetConsensusCard on desktop
 * and stacked above it on mobile.
 *
 * Contents (top → bottom):
 *   1. View badge (UNDERVALUED / FAIR VALUE / OVERVALUED)
 *   2. Conviction bar (ViewGauge variant="bar")
 *   3. Dawo's 12-month target line: `$281.55  (+26.6% vs current)`
 *   4. Mini Dawo scenario rail — Bear / Base / Bull / Now markers only
 *      (no Street markers; that visual lives on StreetConsensusCard)
 *   5. Methodology chip + Tests-in-Nd catalyst chip
 *
 * "View thesis ▸" link in the card footer routes to #symbol/{SYM}/thesis.
 */

import React from "react";
import { ViewGauge } from "./ViewGauge";
import { HeroCard } from "./HeroCard";
import { JargonTerm } from "../shared/JargonTerm";

export type DawoCallCardProps = {
  symbol: string;
  view?: string | null;
  conviction?: number | null;
  currentPrice?: number | null;
  baseTargetPrice?: number | null;
  bearPrice?: number | null;
  bullPrice?: number | null;
  upsidePct?: number | null;
  targetIsProbWeighted?: boolean;
  triadSource?: string | null;
  timeToCatalystDays?: number | null;
  nextCatalystTitle?: string | null;
  onCatalystClick?: () => void;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "UNDERVALUED" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "OVERVALUED" };
  return { color: "var(--tone-warn, #fbbf24)", label: "FAIR VALUE" };
}

function methodologyLabel(targetIsProbWeighted?: boolean, triadSource?: string | null): string {
  if (!targetIsProbWeighted) return "DCF base";
  if (triadSource === "blended_multi_method") return "multi-method";
  if (triadSource === "segment_weighted") return "segment SOTP";
  if (triadSource === "aggregate_dcf") return "DCF";
  if (triadSource === "forward_pe_only") return "forward P/E";
  return "blended";
}

// ── Mini scenario rail — Dawo-only markers (Bear / Base / Bull / Now) ──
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
  const H = 64;
  const padX = 20;
  const railY = 36;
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
    above: boolean;
  };
  const markers: M[] = [
    { key: "bear", price: bearPrice, label: "Bear", color: "var(--tone-bad, #f87171)", above: false },
    { key: "base", price: basePrice, label: "Base", color: viewColor, above: true },
    { key: "bull", price: bullPrice, label: "Bull", color: "var(--tone-good, #4ade80)", above: false },
    { key: "now", price: currentPrice, label: "Now", color: "var(--text)", above: true },
  ];

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" style={{ display: "block" }}>
      {/* Rail */}
      <line x1={padX} y1={railY} x2={W - padX} y2={railY} stroke="rgba(255,255,255,0.16)" strokeWidth={1.5} strokeLinecap="round" />
      {markers.map((m) => {
        if (typeof m.price !== "number") return null;
        const cx = x(m.price);
        const labelY = m.above ? railY - 14 : railY + 18;
        const priceY = m.above ? railY - 4 : railY + 10;
        return (
          <g key={m.key}>
            {m.key === "now" ? (
              <>
                <line x1={cx} y1={railY - 8} x2={cx} y2={railY + 8} stroke={m.color} strokeWidth={2} />
                <circle cx={cx} cy={railY} r={4} fill={m.color} stroke="var(--bg, #0a0b0d)" strokeWidth={1.2} />
              </>
            ) : (
              <polygon
                points={
                  m.above
                    ? `${cx - 4},${railY - 8} ${cx + 4},${railY - 8} ${cx},${railY}`
                    : `${cx - 4},${railY + 8} ${cx + 4},${railY + 8} ${cx},${railY}`
                }
                fill={m.color}
              />
            )}
            <text
              x={cx}
              y={labelY}
              textAnchor="middle"
              fontSize={9}
              fontWeight={700}
              fill="var(--muted)"
              style={{ letterSpacing: "0.06em", textTransform: "uppercase" }}
            >
              {m.label.toUpperCase()}
            </text>
            <text
              x={cx}
              y={priceY}
              textAnchor="middle"
              fontSize={10}
              fontWeight={600}
              fill={m.key === "now" ? "var(--text)" : "var(--muted)"}
              style={{ fontVariantNumeric: "tabular-nums" }}
            >
              ${m.price >= 100 ? Math.round(m.price) : m.price.toFixed(2)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function DawoCallCard(props: DawoCallCardProps) {
  const {
    symbol,
    view,
    conviction,
    currentPrice,
    baseTargetPrice,
    bearPrice,
    bullPrice,
    upsidePct,
    targetIsProbWeighted,
    triadSource,
    timeToCatalystDays,
    nextCatalystTitle,
    onCatalystClick,
  } = props;

  const tone = viewTone(view);
  const methodology = methodologyLabel(targetIsProbWeighted, triadSource);
  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";
  const hasCatalyst =
    typeof timeToCatalystDays === "number" &&
    Number.isFinite(timeToCatalystDays) &&
    timeToCatalystDays >= 0;
  const catalystTone = hasCatalyst
    ? timeToCatalystDays! < 7
      ? "var(--tone-bad, #f87171)"
      : timeToCatalystDays! <= 30
      ? "var(--tone-warn, #fbbf24)"
      : "var(--muted)"
    : "var(--muted)";

  return (
    <HeroCard
      title="Dawo's call"
      accent="dawo"
      footerLink={{ label: "View thesis", href: `#symbol/${symbol.toUpperCase()}/thesis` }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {/* Verdict + conviction */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span
            style={{
              display: "inline-flex",
              padding: "3px 10px",
              borderRadius: 5,
              background: `${tone.color}18`,
              border: `1px solid ${tone.color}50`,
              color: tone.color,
              fontSize: "0.75rem",
              fontWeight: 800,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
            }}
          >
            {tone.label}
          </span>
          {typeof conviction === "number" && conviction > 0 && (
            <ViewGauge view={view} conviction={conviction} variant="bar" size={110} />
          )}
        </div>

        {/* 12-mo target — single canonical line */}
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span
            style={{
              fontSize: "0.6rem",
              fontWeight: 700,
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}
          >
            <JargonTerm term="12-mo target" />
          </span>
          <span
            style={{
              fontSize: "1.15rem",
              fontWeight: 700,
              color: "var(--text)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {typeof baseTargetPrice === "number" ? `$${baseTargetPrice.toFixed(2)}` : "—"}
          </span>
          {hasUpside && (
            <span style={{ fontSize: "0.82rem", fontWeight: 700, color: upsideColor, fontVariantNumeric: "tabular-nums" }}>
              {upsidePct! >= 0 ? "+" : ""}
              {upsidePct!.toFixed(1)}% vs current
            </span>
          )}
        </div>

        {/* Dawo-only scenario rail */}
        <DawoScenarioRail
          bearPrice={bearPrice}
          basePrice={baseTargetPrice}
          bullPrice={bullPrice}
          currentPrice={currentPrice}
          viewColor={tone.color}
        />

        {/* Methodology + catalyst chips */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            title={`Methodology: ${methodology}`}
            style={{
              fontSize: "0.7rem",
              fontWeight: 500,
              color: "var(--muted)",
              padding: "2px 8px",
              borderRadius: 4,
              background: "var(--card2, rgba(255,255,255,0.03))",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
            }}
          >
            <JargonTerm term={methodology} />
          </span>
          {hasCatalyst && (
            <span
              onClick={(e) => {
                e.stopPropagation();
                if (onCatalystClick) onCatalystClick();
              }}
              title={
                nextCatalystTitle
                  ? `Thesis tests in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"} — ${nextCatalystTitle}`
                  : `Thesis tests in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
              }
              style={{
                display: "inline-flex",
                alignItems: "baseline",
                gap: 6,
                fontSize: "0.7rem",
                fontWeight: 600,
                color: catalystTone,
                padding: "2px 8px",
                borderRadius: 4,
                background: `${catalystTone}10`,
                border: `1px solid ${catalystTone}40`,
                cursor: onCatalystClick ? "pointer" : "default",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
                maxWidth: 280,
              }}
            >
              <span aria-hidden style={{ fontSize: "0.78rem" }}>⚡</span>
              <span style={{ color: "var(--muted)", fontWeight: 500, textTransform: "uppercase", letterSpacing: "0.06em", fontSize: "0.6rem" }}>
                Tests in
              </span>
              <span style={{ fontFamily: "var(--mono, ui-monospace, monospace)", fontWeight: 700 }}>
                {timeToCatalystDays}d
              </span>
              {nextCatalystTitle && (
                <span style={{ color: "var(--muted)", fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis" }}>
                  · {nextCatalystTitle}
                </span>
              )}
            </span>
          )}
        </div>
      </div>
    </HeroCard>
  );
}
