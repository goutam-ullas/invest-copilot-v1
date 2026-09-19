"use client";

/**
 * DawoCallCard — Dawo's view on a stock.
 *
 *   Header: "DAWO'S VIEW"  · evidence side-note  · "View thesis ▸"
 *   Body row 1: [MODEL ABOVE PRICE]    12-mo target  $281.55  +26.6%
 *   Body row 2: Bear / Base / Bull / Now mini-rail with prices
 *
 * Row 1 mirrors StreetConsensusCard's row 1 structure
 * ([verdict] + target + upside) so the two cards' target rows
 * align horizontally. Conviction moved into the header as a small
 * tone-colored chip instead of taking the full verdict row.
 */

import React from "react";
import { HeroCard } from "./HeroCard";

// Plain-English names for the model's methods. The card previously said
// "Blended fair value" for every name, which described an average nobody
// could point at; naming the method makes the number checkable.
const METHOD_LABELS: Record<string, string> = {
  dcf: "DCF",
  forward_pe: "Forward P/E",
  peer: "Peer multiples",
  segment_sotp: "Sum of the parts",
  peg: "Growth-adjusted P/E",
  reverse_dcf: "Reverse DCF",
  consensus_pt: "Street target",
};


export type DawoCallCardProps = {
  symbol: string;
  view?: string | null;
  conviction?: number | null;
  currentPrice?: number | null;
  baseTargetPrice?: number | null;
  /** True base-scenario (DCF) price — drives the rail's "Base" marker so it
   *  matches the verdict prose, distinct from the blended headline target. */
  baseScenarioPrice?: number | null;
  /** When true, the headline target is the probability-weighted blend (not a
   *  single scenario), so it's labeled "Blended target" instead of "12-mo target". */
  isBlended?: boolean;
  /** Replaces the POSITIVE/NEUTRAL/NEGATIVE chip on the surface.
   *  `view` is still computed and persisted — the sealed-verdict ledger, the
   *  conviction backtest and portfolio_strategy all key off it — it simply
   *  stops being what a reader sees. */
  methodsVsPrice?: {
    stance?: "supported" | "not_supported" | "split";
    label?: string;
    n_below?: number; n_above?: number;
  } | null;
  /** Which single method the base case rests on, e.g. "dcf". */
  primaryMethod?: string | null;
  /** The spread across our methods — the honest headline, shown beside the point. */
  valuationRange?: {
    low?: number; high?: number; low_method?: string; high_method?: string;
  } | null;
  bearPrice?: number | null;
  bullPrice?: number | null;
  upsidePct?: number | null;
  /** Header title override — e.g. "Your view" when reused as the Idea Lab pin's
   *  twin. Defaults to "Dawo's view". */
  viewLabel?: string;
  /** Header link override. `undefined` → the default "View thesis ▸" link;
   *  `null` → no link (e.g. the Your-view twin has no thesis page); a string →
   *  a custom href with the default "View thesis" label. */
  viewLinkHref?: string | null;
  /** Accent stripe — "dawo" (blue), "street" (muted), or "you" (info/cyan). The
   *  Idea Lab pin uses "you" for the user's active view (distinct from Dawo-blue
   *  and Street-muted) and "street" for the external consensus reference.
   *  Defaults to "dawo". */
  accentColor?: "dawo" | "street" | "you";
  /** Dense mode — tightens row-1 typography (smaller verdict chip + label +
   *  price) and forces row 1 onto a single no-wrap line, so "[verdict] Fair
   *  value $X +Y%" fits a narrow ~300px column (the Idea Lab twin cards). The
   *  Brief hero leaves this unset → unchanged. */
  dense?: boolean;
  /** Override the row-1 fair-value label (defaults to "Blended fair value" when
   *  blended, else "Base case"). The Lab passes "Fair value" to BOTH twins so
   *  the two cards read apples-to-apples. */
  fairValueLabel?: string;
  /** Header subtitle override (rendered in the HeaderCard subtitle slot in
   *  place of the conviction chip). The Lab's Your card passes a muted "Your
   *  model" chip so the two card headers are structurally symmetric. Wins over
   *  the auto conviction chip when provided. */
  headerNote?: React.ReactNode;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "MODEL ABOVE PRICE" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "MODEL BELOW PRICE" };
  return { color: "var(--tone-warn, #fbbf24)", label: "NEAR MODEL RANGE" };
}

function convictionTone(pct: number): { color: string; label: string } {
  if (pct >= 70) return { color: "var(--tone-good, #4ade80)", label: "Strong evidence" };
  if (pct >= 40) return { color: "var(--tone-warn, #fbbf24)", label: "Mixed evidence" };
  return { color: "var(--tone-bad, #f87171)", label: "Thin evidence" };
}

// Compact rail with inline labels under each marker.
function DawoScenarioRail({
  bearPrice,
  basePrice,
  bullPrice,
  currentPrice,
  viewColor,
  dense,
}: {
  bearPrice?: number | null;
  basePrice?: number | null;
  bullPrice?: number | null;
  currentPrice?: number | null;
  viewColor: string;
  /** Dense (Idea Lab 3-up triad): drop the "Now" label from the bottom row so
   *  the four labels don't wrap (Bull spilled to a 2nd row); keeps Bear · Base ·
   *  Bull in clean price order. The Now tick stays on the rail. */
  dense?: boolean;
}) {
  const W = 360;
  const H = 24;
  const padX = 20;
  const railY = 12;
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

  const placed = markers
    .filter((m): m is M & { price: number } => typeof m.price === "number")
    .map((m) => ({ ...m, cx: x(m.price) }))
    .sort((a, b) => a.cx - b.cx);

  // The bottom price labels. In dense mode (the 3-up triad) drop "Now" so the
  // remaining Bear · Base · Bull fit one row in price order (they were wrapping,
  // Bull spilling onto a 2nd row). The SVG rail above still shows the Now tick.
  const labelMarkers = dense ? placed.filter((m) => m.key !== "now") : placed;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        height={H}
        preserveAspectRatio="none"
        style={{ display: "block" }}
      >
        <line
          x1={padX}
          y1={railY}
          x2={W - padX}
          y2={railY}
          stroke="rgba(148,163,184,0.3)"
          strokeWidth={1}
          strokeLinecap="round"
        />
        {placed.map((m) => {
          if (m.key === "now") {
            return (
              <g key={m.key}>
                <line x1={m.cx} y1={railY - 5} x2={m.cx} y2={railY + 5} stroke={m.color} strokeWidth={2} />
                <circle cx={m.cx} cy={railY} r={3.5} fill={m.color} stroke="var(--bg, #0a0b0d)" strokeWidth={1} />
              </g>
            );
          }
          return (
            <circle key={m.key} cx={m.cx} cy={railY} r={3} fill={m.color} stroke="var(--bg, #0a0b0d)" strokeWidth={1} />
          );
        })}
      </svg>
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
        {labelMarkers.map((m) => (
          <span
            key={m.key}
            style={{
              display: "inline-flex",
              alignItems: "baseline",
              gap: 4,
              fontSize: "0.64rem",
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
                fontSize: "0.56rem",
              }}
            >
              {m.label}
            </span>
            <span
              className="rd-num"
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
  const { symbol, view, conviction, currentPrice, baseTargetPrice, baseScenarioPrice, isBlended, methodsVsPrice, primaryMethod, valuationRange, bearPrice, bullPrice, upsidePct, viewLabel, viewLinkHref, accentColor, dense, fairValueLabel, headerNote } = props;

  // The verdict label carried no information: across the eight demo symbols
  // every one read NEUTRAL while expected upside ran from -15.8% to +42.8%.
  // Where the per-method read exists, show what our methods actually say
  // about today's price; fall back to the old chip only on legacy rows.
  const stanceTone: Record<string, { label: string; color: string }> = {
    not_supported: { label: "MODEL BELOW PRICE", color: "var(--tone-bad)" },
    supported:     { label: "MODEL ABOVE PRICE", color: "var(--tone-good)" },
    split:         { label: "METHODS SPLIT", color: "var(--tone-warn)" },
  };
  const stance = methodsVsPrice?.stance;
  const tone = (stance && stanceTone[stance]) || viewTone(view);
  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  // Conviction lives in the card header as a side-note chip — label
  // only (no numeric score, which is meaningless to users without a
  // known scale). Tooltip preserves the raw number for power users.
  const convictionChip =
    typeof conviction === "number" && conviction > 0 ? (
      (() => {
        const t = convictionTone(conviction);
        return (
          <span
            title={`Evidence score ${Math.round(conviction)} / 100`}
            style={{
              display: "inline-flex",
              alignItems: "center",
              fontSize: "0.6rem",
              fontWeight: 700,
              color: t.color,
              padding: "2px 7px",
              borderRadius: 4,
              background: `${t.color}10`,
              border: `1px solid ${t.color}30`,
              letterSpacing: "0.06em",
              whiteSpace: "nowrap",
              textTransform: "uppercase",
            }}
          >
            {t.label}
          </span>
        );
      })()
    ) : null;

  // Header link: undefined → default thesis link; null → no link; string → custom.
  const headerLink =
    viewLinkHref === undefined
      ? { label: "View thesis", href: `#symbol/${symbol.toUpperCase()}/thesis` }
      : viewLinkHref
      ? { label: "View thesis", href: viewLinkHref }
      : undefined;

  return (
    <HeroCard
      title={viewLabel ?? "Dawo's view"}
      accent={accentColor ?? "dawo"}
      subtitle={headerNote ?? convictionChip}
      headerLink={headerLink}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
        {/* Row 1 — verdict + target + upside (matches Street card row 1). Dense
            mode (the Idea Lab twins) tightens the type and forces a single
            no-wrap line so "[verdict] Fair value $X +Y%" fits a ~300px column. */}
        <div
          style={{
            display: "flex",
            flexWrap: dense ? "nowrap" : "wrap",
            alignItems: "baseline",
            gap: dense ? 6 : 8,
            minWidth: 0,
          }}
        >
          <span
            className="rd-display"
            style={{
              display: "inline-flex",
              flexShrink: 0,
              padding: dense ? "1px 6px" : "2px 8px",
              borderRadius: 4,
              background: `${tone.color}18`,
              border: `1px solid ${tone.color}50`,
              color: tone.color,
              fontSize: dense ? "0.6rem" : "0.7rem",
              fontWeight: 800,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
              whiteSpace: "nowrap",
            }}
          >
            {tone.label}
          </span>
          <span style={{ display: "inline-flex", alignItems: "baseline", gap: dense ? 5 : 6, minWidth: 0 }}>
            {/* Dense (Idea Lab 3-up triad): drop the inline fair-value label —
                three cards squeeze the row so it truncated to "F…"/"C…", and the
                header chip already disambiguates each card ("CONSENSUS" /
                "YOUR MODEL" / conviction). Non-dense (Brief hero) keeps it. */}
            {!dense && (
              <span
                style={{
                  fontSize: "0.58rem",
                  fontWeight: 700,
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.08em",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  minWidth: 0,
                }}
              >
                {fairValueLabel ??
                  (isBlended
                    ? "Blended fair value"
                    : primaryMethod
                    ? `Base case · ${METHOD_LABELS[primaryMethod] ?? primaryMethod}`
                    : "Base case")}
              </span>
            )}
            <span
              className="rd-num"
              style={{
                fontSize: dense ? "0.85rem" : "0.9rem",
                fontWeight: 700,
                color: "var(--text)",
                fontVariantNumeric: "tabular-nums",
                whiteSpace: "nowrap",
              }}
            >
              {typeof baseTargetPrice === "number" ? `$${baseTargetPrice.toFixed(2)}` : "—"}
            </span>
            {hasUpside && (
              <span className="rd-num" style={{ fontSize: dense ? "0.68rem" : "0.72rem", fontWeight: 700, color: upsideColor, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
                {upsidePct! >= 0 ? "+" : ""}
                {upsidePct!.toFixed(1)}%
              </span>
            )}
          </span>
        </div>

        {/* What our methods say about today's price — the informative half of
            what the verdict chip used to occupy. */}
        {!dense && methodsVsPrice?.label && (
          <div style={{ fontSize: "0.7rem", color: "var(--text-2)", marginTop: 1 }}>
            {methodsVsPrice.label}
            {typeof methodsVsPrice.n_below === "number" &&
             typeof methodsVsPrice.n_above === "number" &&
             methodsVsPrice.stance === "split" && (
              <span style={{ color: "var(--muted)" }}>
                {" "}({methodsVsPrice.n_below} below, {methodsVsPrice.n_above} above)
              </span>
            )}
          </div>
        )}

        {/* The spread across methods. A single number implies the methods
            agreed; where they do not, that gap is the finding — so it is shown
            rather than averaged away. */}
        {!dense && valuationRange
          && typeof valuationRange.low === "number"
          && typeof valuationRange.high === "number" && (
          <div
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              marginTop: 2,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            Our methods:{" "}
            <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", color: "var(--text-2)" }}>
              ${valuationRange.low.toFixed(2)}–${valuationRange.high.toFixed(2)}
            </span>
            {valuationRange.low_method && valuationRange.high_method && (
              <>
                {" "}({METHOD_LABELS[valuationRange.low_method] ?? valuationRange.low_method}
                {" vs "}
                {METHOD_LABELS[valuationRange.high_method] ?? valuationRange.high_method})
              </>
            )}
          </div>
        )}

        {/* Row 2 — scenario rail. "Base" uses the true base scenario (not the
            blended headline) so it matches the verdict prose's "base case". */}
        <DawoScenarioRail
          bearPrice={bearPrice}
          basePrice={baseScenarioPrice ?? baseTargetPrice}
          bullPrice={bullPrice}
          currentPrice={currentPrice}
          viewColor={tone.color}
          dense={dense}
        />
      </div>
    </HeroCard>
  );
}
