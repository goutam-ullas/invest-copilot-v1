"use client";

/**
 * StreetConsensusCard — what the sell-side is saying, in a self-contained card.
 *
 * Replaces the standalone ConsensusSparklines row + the Street markers
 * on the retired TargetStrip. Mounts side-by-side with DawoCallCard on
 * desktop, stacked below it on mobile.
 *
 * Contents (top → bottom):
 *   1. Summary line: `BUY · 65 analysts · Avg target $300 (+34.2% vs current)`
 *      + optional 90d trend chip (↑ +Xpp / ↓ -Xpp)
 *   2. Three sparklines in a 3-column grid:
 *        - Target $ (consensus target_mean over 12mo + high/low band)
 *        - Rating (consensus_rating, 1-5 scale)
 *        - Buy share ((strong_buy + buy) / total over 12mo)
 *   3. Footer link → /valuation tab for the full ConsensusTrendPanel
 *
 * Self-hides entirely when fewer than 3 history rows are present (cold
 * symbol / ETF / sparse coverage).
 */

import React from "react";
import type { ConsensusTrendRatingFullRow } from "@/lib/client";
import { streetRatingLabel } from "@/lib/signals";
import { useFormat } from "@/lib/useFormat";
import { HeroCard } from "./HeroCard";

export type StreetConsensusCardProps = {
  symbol: string;
  history: ConsensusTrendRatingFullRow[];
  currentPrice?: number | null;
  /** Authoritative sell-side consensus target — the analyst-captured
   *  `ck.sell_side_pt` (+ low/high). This is the SAME value the rest of the
   *  hero shows (target spine + ThreeWayCompare divergence), so surfacing it
   *  here keeps the whole hero internally consistent. The `rating_history`
   *  `target_mean` snapshot below is refreshed separately and can drift or go
   *  degenerate (FMP intermittently returns mean==high==low across dozens of
   *  analysts, e.g. NVDA $139), so it's used only for the trend sparkline's
   *  shape — never as the headline. Falls back to the latest non-degenerate
   *  history target when no analyst capture exists (ETFs / uncovered names). */
  consensusMean?: number | null;
  consensusLow?: number | null;
  consensusHigh?: number | null;
  /** 90-day rating-trend chip data. Computed in SymbolHero. */
  ratingTrend90d?: {
    delta_pp: number;
    label_before: string | null;
    label_after: string | null;
  } | null;
  /** Fetch lifecycle for the underlying /engines/consensus-trend call.
   *  Drives the empty-state branching so we don't show "not available"
   *  while the fetch is still in flight or temporarily errored. */
  status?: "loading" | "ready" | "error";
};

const PANEL_H = 60;
const CHART_H = 22;
const CHART_PAD_X = 4;

function consensusColor(rating: number | null | undefined): string {
  if (rating == null) return "var(--muted)";
  if (rating >= 3.5) return "var(--tone-good)";
  if (rating >= 2.5) return "var(--muted)";
  return "var(--tone-bad)";
}

// A consensus price-target snapshot is unreliable when its mean, high, and low
// are all present and identical while multiple analysts cover the name — a real
// aggregate over many analysts always carries dispersion. FMP's
// price-target-consensus endpoint intermittently returns such degenerate rows
// (observed NVDA 2026-06: mean=high=low=$139 across 62 analysts), which would
// otherwise render as a wrong headline target and a flat zero-width band that
// contradicts the BUY rating. Drop these from the target series + headline; the
// rating-mix / buy-share series on the same row stay valid and are kept.
const MIN_ANALYSTS_FOR_DISPERSION = 3;
function targetIsDegenerate(r: ConsensusTrendRatingFullRow): boolean {
  const { target_mean: m, target_high: h, target_low: l } = r;
  if (m == null || h == null || l == null) return false;
  if (!(Number.isFinite(m) && Number.isFinite(h) && Number.isFinite(l))) return false;
  if (!(m === h && h === l)) return false;
  const n = r.strong_buy + r.buy + r.hold + r.sell + r.strong_sell;
  return n >= MIN_ANALYSTS_FOR_DISPERSION;
}
function hasValidTarget(r: ConsensusTrendRatingFullRow): boolean {
  return (
    r.target_mean != null &&
    Number.isFinite(r.target_mean) &&
    !targetIsDegenerate(r)
  );
}

function pathFromPoints(xs: number[], ys: number[]): string {
  if (xs.length === 0) return "";
  let d = `M ${xs[0]} ${ys[0]}`;
  for (let i = 1; i < xs.length; i++) d += ` L ${xs[i]} ${ys[i]}`;
  return d;
}

type SparklineProps = {
  title: string;
  primary: React.ReactNode;
  secondary: React.ReactNode;
  children: React.ReactNode;
  tooltip?: string;
  onClick?: () => void;
};

function Sparkline({ title, primary, secondary, children, tooltip, onClick }: SparklineProps) {
  // Hover styling matches the OpportunityCard / InsightCard family:
  // border-color shifts to the brand accent + a small bg lift on hover.
  // Pure CSS :hover (via a className) so the effect works for keyboard
  // focus and synthetic events too. Click navigates to the full
  // ConsensusTrendPanel on the Valuation tab.
  return (
    <>
      <style>{`
        .dawo-street-sparkline-tile {
          display: flex;
          flex-direction: column;
          background: var(--bg-inset);
          border: 1px solid var(--border, rgba(255,255,255,0.06));
          border-radius: 6px;
          overflow: hidden;
          transition: border-color 0.15s, background 0.15s;
        }
        .dawo-street-sparkline-tile.is-clickable {
          cursor: pointer;
        }
        .dawo-street-sparkline-tile.is-clickable:hover,
        .dawo-street-sparkline-tile.is-clickable:focus-visible {
          border-color: rgba(26,143,212,0.4);
          background: var(--bg-inset);
          outline: none;
        }
      `}</style>
      <div
        className={`dawo-street-sparkline-tile${onClick ? " is-clickable" : ""}`}
        title={tooltip}
        onClick={onClick}
        role={onClick ? "button" : undefined}
        tabIndex={onClick ? 0 : undefined}
        onKeyDown={
          onClick
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onClick();
                }
              }
            : undefined
        }
      >
        <div style={{ padding: "6px 8px 0" }}>
          <div
            style={{
              fontSize: "0.58rem",
              color: "var(--muted)",
              fontWeight: 700,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
            }}
          >
            {title}
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 6 }}>
            <span style={{ fontSize: "0.82rem", fontWeight: 700 }}>{primary}</span>
            <span style={{ fontSize: "0.6rem", color: "var(--muted)" }}>{secondary}</span>
          </div>
        </div>
        {/* preserveAspectRatio="none" + explicit height: SVG fills its container
            exactly without aspect-ratio padding. */}
        <svg
          viewBox={`0 0 100 ${CHART_H}`}
          width="100%"
          height={CHART_H}
          preserveAspectRatio="none"
          style={{ display: "block" }}
        >
          {children}
        </svg>
      </div>
    </>
  );
}

export function StreetConsensusCard({ symbol, history, currentPrice, consensusMean, consensusLow, consensusHigh, ratingTrend90d, status }: StreetConsensusCardProps) {
  const { fmtC } = useFormat();

  // Always keep the slot reserved in the hero grid. The state surfaced
  // depends on `status`:
  //   loading → muted "Loading sell-side history…" skeleton
  //   error   → friendly retry-cue with a refresh affordance
  //   ready   → either the full card (≥3 rows) or the "not available"
  //             placeholder (confirmed empty)
  // Previously all three fell through to the same "not available" copy,
  // which made transient fetch failures look identical to a genuinely
  // cold symbol.
  if (status === "loading") {
    return (
      <HeroCard
        title="Street consensus"
        accent="street"
        headerLink={{ label: "Full history", href: `#symbol/${symbol.toUpperCase()}/valuation` }}
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            minHeight: 96,
            padding: "8px 0",
          }}
        >
          <div style={{ height: 14, background: "var(--bg-inset)", borderRadius: 4, width: "70%" }} />
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, 1fr)",
              gap: 6,
              marginTop: 4,
            }}
          >
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                style={{
                  height: 56,
                  background: "var(--bg-inset)",
                  border: "1px solid var(--border, rgba(255,255,255,0.06))",
                  borderRadius: 6,
                }}
              />
            ))}
          </div>
        </div>
      </HeroCard>
    );
  }

  if (status === "error") {
    return (
      <HeroCard
        title="Street consensus"
        accent="street"
        headerLink={{ label: "Full history", href: `#symbol/${symbol.toUpperCase()}/valuation` }}
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            minHeight: 96,
            fontSize: "0.78rem",
            color: "var(--muted)",
            textAlign: "center",
            padding: "0 12px",
            gap: 6,
          }}
        >
          <span>Couldn&apos;t load Street consensus.</span>
          <button
            type="button"
            onClick={() => {
              if (typeof window !== "undefined") window.location.reload();
            }}
            style={{
              background: "none",
              border: "1px solid var(--border, rgba(255,255,255,0.12))",
              borderRadius: 4,
              padding: "4px 10px",
              fontSize: "0.72rem",
              color: "var(--accent, #1A8FD4)",
              cursor: "pointer",
            }}
          >
            Refresh page
          </button>
        </div>
      </HeroCard>
    );
  }

  // status === "ready" (or undefined for legacy callers).
  // Truly empty (no sell-side data at all): ETFs, micro-caps. Previously this
  // gated on <3 rows, which hid the CURRENT consensus for any name with only
  // 1–2 snapshots (the majority — sell_side_ratings accrues history slowly).
  // Now: with ≥1 row we render the current consensus; the 12-month trend
  // sparklines self-guard on ≥2 points and appear as snapshots accrue.
  if (!history || history.length < 1) {
    return (
      <HeroCard
        title="Street consensus"
        accent="street"
        headerLink={{ label: "Full history", href: `#symbol/${symbol.toUpperCase()}/valuation` }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            minHeight: 96,
            fontSize: "0.78rem",
            color: "var(--muted)",
            textAlign: "center",
            padding: "0 12px",
          }}
        >
          12-month sell-side history not yet available for this symbol.
        </div>
      </HeroCard>
    );
  }

  const latest = history[history.length - 1];
  const earliest = history[0];

  // Derived series (using a 0-100 x range; SVG scales to fill via
  // preserveAspectRatio="none").
  const n = history.length;
  // <3 snapshots → no real 12-month trend yet. Show the current consensus but
  // suppress the misleading "from {12mo ago}" deltas (with 1 row, earliest ===
  // latest) and note that the trend is still building.
  const thinHistory = n < 3;
  const xStep = n > 1 ? (100 - 2 * CHART_PAD_X) / (n - 1) : 0;
  const xs = history.map((_, i) => CHART_PAD_X + i * xStep);

  // Drop degenerate snapshots (mean==high==low across many analysts) so a
  // corrupt FMP row doesn't yank the trend line down or paint a flat band.
  const tmSeries = history.map((r) => (targetIsDegenerate(r) ? NaN : r.target_mean ?? NaN));
  const tlSeries = history.map((r) => (targetIsDegenerate(r) ? NaN : r.target_low ?? NaN));
  const thSeries = history.map((r) => (targetIsDegenerate(r) ? NaN : r.target_high ?? NaN));
  const crSeries = history.map((r) => r.consensus_rating ?? NaN);
  const buyShareSeries = history.map((r) => {
    const total = r.strong_buy + r.buy + r.hold + r.sell + r.strong_sell;
    return total > 0 ? (r.strong_buy + r.buy) / total : NaN;
  });

  const validNums = (arr: number[]) => arr.filter((v) => Number.isFinite(v));

  function scaleY(values: number[], range: [number, number] | null = null): number[] {
    const valid = validNums(values);
    if (valid.length === 0) return values.map(() => NaN);
    const yMin = range ? range[0] : Math.min(...valid);
    const yMax = range ? range[1] : Math.max(...valid);
    const span = yMax - yMin || 1;
    return values.map((v) => (Number.isFinite(v) ? CHART_H - ((v - yMin) / span) * CHART_H : NaN));
  }

  // ── Target $ sparkline ──
  let targetSvg: React.ReactNode = null;
  if (validNums(tmSeries).length >= 2) {
    const allVals = [...validNums(tmSeries), ...validNums(tlSeries), ...validNums(thSeries)];
    const range: [number, number] = [Math.min(...allVals), Math.max(...allVals)];
    const tmYs = scaleY(tmSeries, range);
    const tlYs = scaleY(tlSeries, range);
    const thYs = scaleY(thSeries, range);

    let bandPath: string | null = null;
    if (validNums(tlYs).length >= 2 && validNums(thYs).length >= 2) {
      const topPts: [number, number][] = [];
      const botPts: [number, number][] = [];
      for (let i = 0; i < xs.length; i++) {
        if (Number.isFinite(thYs[i])) topPts.push([xs[i], thYs[i]]);
        if (Number.isFinite(tlYs[i])) botPts.push([xs[i], tlYs[i]]);
      }
      if (topPts.length >= 2 && botPts.length >= 2) {
        botPts.reverse();
        const pts = [...topPts, ...botPts];
        bandPath = `M ${pts[0][0]} ${pts[0][1]}` + pts.slice(1).map((p) => ` L ${p[0]} ${p[1]}`).join("") + " Z";
      }
    }
    const meanPath = pathFromPoints(
      xs.filter((_, i) => Number.isFinite(tmYs[i])),
      tmYs.filter((v) => Number.isFinite(v)),
    );
    targetSvg = (
      <>
        {bandPath && <path d={bandPath} fill="rgba(26,143,212,0.14)" stroke="none" />}
        <path d={meanPath} fill="none" stroke="var(--accent, #1A8FD4)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      </>
    );
  }

  // ── Rating sparkline (1-5 scale) ──
  let ratingSvg: React.ReactNode = null;
  if (validNums(crSeries).length >= 2) {
    const ys = scaleY(crSeries, [1.0, 5.0]);
    const path = pathFromPoints(
      xs.filter((_, i) => Number.isFinite(ys[i])),
      ys.filter((v) => Number.isFinite(v)),
    );
    ratingSvg = (
      <path d={path} fill="none" stroke={consensusColor(latest.consensus_rating)} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    );
  }

  // ── Buy share sparkline (area, 0-100%) ──
  let buyShareSvg: React.ReactNode = null;
  if (validNums(buyShareSeries).length >= 2) {
    const ys = scaleY(buyShareSeries, [0, 1]);
    const validIdx = ys.map((y, i) => (Number.isFinite(y) ? i : -1)).filter((i) => i >= 0);
    if (validIdx.length >= 2) {
      const xsV = validIdx.map((i) => xs[i]);
      const ysV = validIdx.map((i) => ys[i]);
      const linePath = pathFromPoints(xsV, ysV);
      const areaPath =
        linePath + ` L ${xsV[xsV.length - 1]} ${CHART_H} L ${xsV[0]} ${CHART_H} Z`;
      buyShareSvg = (
        <>
          <path d={areaPath} fill="rgba(34,197,94,0.15)" stroke="none" />
          <path d={linePath} fill="none" stroke="var(--tone-good)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
        </>
      );
    }
  }

  // ── Summary line values ──
  const latestRatingLabel = streetRatingLabel(latest.consensus_rating).toUpperCase();
  const latestTotal =
    latest.strong_buy + latest.buy + latest.hold + latest.sell + latest.strong_sell;
  const latestBuyShare =
    latestTotal > 0 ? (latest.strong_buy + latest.buy) / latestTotal : null;
  const earliestTotal =
    earliest.strong_buy + earliest.buy + earliest.hold + earliest.sell + earliest.strong_sell;
  const earliestBuyShare =
    earliestTotal > 0 ? (earliest.strong_buy + earliest.buy) / earliestTotal : null;

  // Headline consensus target. Authoritative source = the analyst-captured
  // `ck.sell_side_pt` (passed as `consensusMean`) — identical to what the
  // target spine + ThreeWayCompare render, so the whole hero agrees. Fall
  // back to the latest NON-degenerate rating-history snapshot only when no
  // analyst capture exists (ETFs / uncovered names).
  const latestValidTarget = (() => {
    for (let i = history.length - 1; i >= 0; i--) {
      if (hasValidTarget(history[i])) return history[i];
    }
    return null;
  })();
  const earliestValidTarget = history.find(hasValidTarget) ?? null;
  const hasTargetTrend = validNums(tmSeries).length >= 2;

  const avgTargetVal =
    typeof consensusMean === "number" && Number.isFinite(consensusMean)
      ? consensusMean
      : latestValidTarget?.target_mean ?? null;
  const hasAvgTarget = typeof avgTargetVal === "number" && Number.isFinite(avgTargetVal);
  const avgTargetUpside =
    hasAvgTarget && typeof currentPrice === "number" && currentPrice > 0
      ? ((avgTargetVal! - currentPrice) / currentPrice) * 100
      : null;
  const avgTargetUpsideColor =
    avgTargetUpside === null
      ? "var(--muted)"
      : avgTargetUpside >= 0
      ? "var(--tone-good)"
      : "var(--tone-bad)";

  // 90d trend chip (mirrors the badge that used to render on TargetStrip)
  const showTrendChip =
    ratingTrend90d && Math.abs(ratingTrend90d.delta_pp) >= 0.5;
  const trendColor = !ratingTrend90d
    ? "var(--muted)"
    : ratingTrend90d.delta_pp >= 5
    ? "var(--tone-good)"
    : ratingTrend90d.delta_pp <= -5
    ? "var(--tone-bad)"
    : "var(--muted)";
  const trendArrow = !ratingTrend90d
    ? ""
    : ratingTrend90d.delta_pp > 0
    ? "↑"
    : ratingTrend90d.delta_pp < 0
    ? "↓"
    : "→";

  return (
    <HeroCard
      title="Street consensus"
      subtitle={
        <span>
          {latestTotal > 0 ? `${latestTotal} analysts` : "limited coverage"}
        </span>
      }
      accent="street"
      headerLink={{ label: "Full history", href: `#symbol/${symbol.toUpperCase()}/valuation` }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0 }}>
        {/* Summary line */}
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: 8 }}>
          <span
            style={{
              display: "inline-flex",
              padding: "2px 8px",
              borderRadius: 4,
              background: `${consensusColor(latest.consensus_rating)}18`,
              border: `1px solid ${consensusColor(latest.consensus_rating)}50`,
              color: consensusColor(latest.consensus_rating),
              fontSize: "0.7rem",
              fontWeight: 800,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
              whiteSpace: "nowrap",
            }}
            title={
              latest.consensus_rating != null
                ? `Sell-side consensus rating: ${latest.consensus_rating.toFixed(2)} / 5.0`
                : "no consensus rating"
            }
          >
            {latestRatingLabel}
          </span>
          {showTrendChip && ratingTrend90d && (
            <span
              title={
                ratingTrend90d.label_before && ratingTrend90d.label_after
                  ? `Sell-side mix shifted ${ratingTrend90d.delta_pp >= 0 ? "+" : ""}${ratingTrend90d.delta_pp.toFixed(1)}pp over 3mo · ${ratingTrend90d.label_before} → ${ratingTrend90d.label_after}`
                  : `Sell-side mix shifted ${ratingTrend90d.delta_pp >= 0 ? "+" : ""}${ratingTrend90d.delta_pp.toFixed(1)}pp over 3 months`
              }
              style={{
                display: "inline-flex",
                alignItems: "baseline",
                gap: 4,
                padding: "2px 8px",
                fontSize: "0.66rem",
                fontWeight: 700,
                borderRadius: 4,
                background: `${trendColor}10`,
                border: `1px solid ${trendColor}30`,
                color: trendColor,
                letterSpacing: "0.04em",
              }}
            >
              <span aria-hidden>{trendArrow}</span>
              <span className="rd-num">
                {ratingTrend90d.delta_pp >= 0 ? "+" : ""}
                {ratingTrend90d.delta_pp.toFixed(0)}pp 90d
              </span>
            </span>
          )}
          {hasAvgTarget && (
            <span style={{ display: "inline-flex", alignItems: "baseline", gap: 6, minWidth: 0 }}>
              <span
                style={{
                  fontSize: "0.58rem",
                  fontWeight: 700,
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.08em",
                }}
              >
                Avg target
              </span>
              <span className="rd-num" style={{ fontSize: "0.9rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
                {fmtC(avgTargetVal!)}
              </span>
              {avgTargetUpside !== null && (
                <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 700, color: avgTargetUpsideColor, fontVariantNumeric: "tabular-nums" }}>
                  {avgTargetUpside >= 0 ? "+" : ""}
                  {avgTargetUpside.toFixed(1)}%
                </span>
              )}
            </span>
          )}
        </div>

        {/* Three sparklines in a 3-col grid. Each tile clicks through to
            the full ConsensusTrendPanel on the Valuation tab; hover
            styling mirrors OpportunityCard / InsightCard (border-color
            shifts to accent + small bg lift). */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(3, 1fr)",
            gap: 6,
          }}
        >
          <Sparkline
            title="Target $"
            primary={<span className="rd-num">{hasAvgTarget ? fmtC(avgTargetVal!) : "—"}</span>}
            secondary={hasTargetTrend && earliestValidTarget?.target_mean != null ? <span className="rd-num">{`from ${fmtC(earliestValidTarget.target_mean)}`}</span> : ""}
            tooltip={`Sell-side consensus price target. Latest ${hasAvgTarget ? fmtC(avgTargetVal!) : "—"}${
              typeof consensusLow === "number" && Number.isFinite(consensusLow) &&
              typeof consensusHigh === "number" && Number.isFinite(consensusHigh)
                ? ` (range ${fmtC(consensusLow)}–${fmtC(consensusHigh)})`
                : ""
            }${hasTargetTrend && earliestValidTarget?.target_mean != null ? `; 12mo ago ${fmtC(earliestValidTarget.target_mean)}` : ""}. Click for full Street history.`}
            onClick={() => {
              window.location.hash = `#symbol/${symbol.toUpperCase()}/valuation`;
            }}
          >
            {targetSvg}
          </Sparkline>

          <Sparkline
            title="Rating"
            primary={
              <span style={{ color: consensusColor(latest.consensus_rating) }}>
                {latestRatingLabel}
              </span>
            }
            secondary={
              latest.consensus_rating != null
                ? <span className="rd-num">{`${latest.consensus_rating.toFixed(1)}/5`}</span>
                : ""
            }
            tooltip={`12-month history of consensus_rating (1-5 scale, higher = more bullish). Latest ${latest.consensus_rating?.toFixed(2) ?? "—"}. Click for full Street history.`}
            onClick={() => {
              window.location.hash = `#symbol/${symbol.toUpperCase()}/valuation`;
            }}
          >
            {ratingSvg}
          </Sparkline>

          <Sparkline
            title="Buy share"
            primary={
              <span className="rd-num" style={{ color: "var(--tone-good)" }}>
                {latestBuyShare != null ? `${Math.round(latestBuyShare * 100)}%` : "—"}
              </span>
            }
            secondary={
              !thinHistory && earliestBuyShare != null ? <span className="rd-num">{`from ${Math.round(earliestBuyShare * 100)}%`}</span> : ""
            }
            tooltip={`12-month history of (Strong Buy + Buy) as share of all rated analysts. Latest ${latestBuyShare != null ? Math.round(latestBuyShare * 100) + "%" : "—"}. Click for full Street history.`}
            onClick={() => {
              window.location.hash = `#symbol/${symbol.toUpperCase()}/valuation`;
            }}
          >
            {buyShareSvg}
          </Sparkline>
        </div>

        {thinHistory && (
          <span style={{ fontSize: "0.66rem", color: "var(--muted)", lineHeight: 1.4 }}>
            12-month trend builds as sell-side coverage refreshes.
          </span>
        )}
      </div>
    </HeroCard>
  );
}
