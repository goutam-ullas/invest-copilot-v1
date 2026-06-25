"use client";

/**
 * ThreeWayCompare — variant perception made concrete (You / Dawo / Street).
 *
 * The redesign L2 surface. Composes the existing valuation pieces into one
 * unified comparison of three 12-month views on a single price axis:
 *
 *   • Dawo   — the real Monte-Carlo `price_distribution` (the same KDE the L1
 *              standalone distribution rendered; this SUPERSEDES it — there is
 *              only ONE distribution surface in the hero under the flag).
 *   • Street — an approximate normal-ish band from sell-side targets
 *              (low / mean / high + dispersion). Explicitly labelled as an
 *              approximation of the analyst sample, not a simulated path set.
 *   • You    — ONLY when the user has edits (`yourView.hasEdits`): a
 *              scenario-probability mixture approximation of their repriced
 *              fair value. A client-side APPROXIMATION (NOT a re-Monte-Carlo),
 *              labelled as such. Dormant until the Idea Lab (L3) lets users
 *              edit — that's expected.
 *
 * Two views, toggle (distribution default):
 *   1. Distribution overlay — the three curves on one price X-axis.
 *   2. Target ladder        — bear→base→bull spans + expected markers,
 *                              reusing FootballFieldChart.
 *
 * Plus the divergence callout (Dawo target vs Street mean, phrased
 * "Dawo sees +X% vs the Street") with the variant_perception prose, and the
 * "why You differ" diff (reuses YourViewCard.summarizeDrivers + a compact
 * diff table driven by the same `changed` rows).
 *
 * ANCHORING (critical): this component never re-derives the headline. The
 * Dawo curve is the published `price_distribution`; the target rows read the
 * published target consts passed from SymbolHero (which resolve to
 * `stress_summary.expected_price` / scenario prices upstream). The "You"
 * curve is a labelled mixture approximation only.
 *
 * Tokens only — `--tone-*` for verdict/direction, the neutral ramp for data,
 * the accent for the toggle affordance. Recharts can't resolve CSS var() in
 * SVG attrs, so chart strokes come from `getChartColors()`/`getSeriesColors()`.
 */

import React, { useMemo, useState } from "react";
import {
  Area,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PriceDistribution } from "@/lib/symbolTypes";
import type { AssumptionDiff } from "@/lib/client";
import { getChartColors } from "@/components/charts/theme";
import { SectionHeader } from "../valuation/ScenarioBars";
import { FootballFieldChart, type FootballFieldMethod } from "../valuation/FootballFieldChart";
import { summarizeDrivers, type YourViewSummary } from "../hero/YourViewCard";
import { useIsMobile } from "@/lib/useIsMobile";

export type ThreeWayCompareProps = {
  symbol: string;
  /** Current/live price — the reference line + divergence denominator base. */
  currentPrice: number | null;
  /** Dawo's real Monte-Carlo distribution (the same payload L1 rendered). */
  distribution: PriceDistribution | null;
  /** Dawo target cascade (already resolved in SymbolHero). */
  targetLow: number | null;
  targetBase: number | null;
  targetHigh: number | null;
  /** Dawo's published probability-weighted expected price (the headline). */
  expectedPrice: number | null;
  /** Street consensus targets. */
  streetMean: number | null;
  streetLow: number | null;
  streetHigh: number | null;
  /** Street dispersion (fractional std of analyst targets), when available. */
  streetDispersion: number | null;
  /** What Dawo sees that the Street misses (prose) — the variant perception. */
  variantPerception: string | null;
  /** The user's reworked counter-thesis. "You" curve + diff render only when
   *  hasEdits. Dormant until the Idea Lab (L3) is shipped. */
  yourView?: YourViewSummary | null;
  /** Initial view. Default "distribution" (the hero L2 surface). The Street
   *  area (M3) passes "ladder" so the consolidated Street view leads with the
   *  point-estimate target ladder (the deep Dawo-vs-Street divergence read);
   *  the toggle still flips to the distribution overlay. Additive — existing
   *  callers (hero, Idea Lab) keep the distribution default byte-identically. */
  defaultView?: "distribution" | "ladder";
  /** Compact mode (the Idea Lab pin): chart + toggle + legend only — drop the
   *  Dawo-vs-Street divergence callout, variant prose, and the why-you-differ
   *  diff so the pinned panel stays light. Those live in the Brief / Street, and
   *  the Lab's full "what changed" detail sits below the controls. Default false
   *  → all other callers (hero, Street) render unchanged. */
  compact?: boolean;
};

const NEUTRAL_INK = "var(--text-2, var(--muted))";

function fmtPrice(n: number | null | undefined, decimals = 0): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `$${n.toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

/** Linear-interpolate Dawo's KDE (x ascending) onto an arbitrary x. Outside
 *  the sampled domain → 0 (the simulation produced no mass there). */
function interpKde(xs: number[], ys: number[], x: number): number {
  const n = xs.length;
  if (n === 0) return 0;
  if (x <= xs[0] || x >= xs[n - 1]) return 0;
  // binary search for the bracketing interval
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (xs[mid] <= x) lo = mid;
    else hi = mid;
  }
  const x0 = xs[lo];
  const x1 = xs[hi];
  const t = x1 === x0 ? 0 : (x - x0) / (x1 - x0);
  return (ys[lo] ?? 0) * (1 - t) + (ys[hi] ?? 0) * t;
}

/** Unnormalized gaussian density at x for the given centre + std. */
function gauss(x: number, mu: number, sigma: number): number {
  if (!(sigma > 0)) return 0;
  const z = (x - mu) / sigma;
  return Math.exp(-0.5 * z * z);
}

/**
 * youDistribution — a CLIENT-SIDE APPROXIMATION of the user's view as a
 * scenario-probability mixture, returned as a density evaluator over price.
 *
 * The `yourView` summary carries the repriced expected fair value (an
 * anchored delta on top of Dawo's published headline — never a replacement),
 * not a fresh bear/base/bull triad. So we approximate "your" outcome cloud as
 * a single mode centred on `yourView.expected`, with a spread borrowed from
 * Dawo's own distribution width (p10..p90) so the curve reads at a comparable
 * scale. This is deliberately NOT a re-Monte-Carlo — it's a labelled sketch of
 * where your edits move the centre of mass. The exact view is the ladder
 * toggle (point estimates).
 */
function youDistribution(
  expected: number | null,
  spread: number,
): ((x: number) => number) | null {
  if (expected == null || !Number.isFinite(expected) || !(spread > 0)) return null;
  return (x: number) => gauss(x, expected, spread);
}

export function ThreeWayCompare({
  symbol,
  currentPrice,
  distribution,
  targetLow,
  targetBase,
  targetHigh,
  expectedPrice,
  streetMean,
  streetLow,
  streetHigh,
  streetDispersion,
  variantPerception,
  yourView,
  defaultView = "distribution",
  compact = false,
}: ThreeWayCompareProps) {
  const isMobile = useIsMobile();
  const cc = getChartColors();
  const [view, setView] = useState<"distribution" | "ladder">(defaultView);
  const [whyOpen, setWhyOpen] = useState(false);

  const hasYou = Boolean(yourView?.hasEdits && yourView?.expected != null);
  const dawoBase: number | null = expectedPrice ?? targetBase;

  // ─── Street band shape ──────────────────────────────────────────────────
  // Approximate the analyst sample as a normal centred on the consensus mean.
  // Prefer an explicit dispersion (fractional std); else derive an effective
  // std from the high/low spread (treat low..high as a ~±1σ band → /2). This
  // is a band approximation of the sample, NOT a simulated path set — labelled.
  const streetSigma: number | null = useMemo(() => {
    if (streetMean == null || !Number.isFinite(streetMean)) return null;
    if (streetDispersion != null && streetDispersion > 0) {
      return Math.abs(streetMean) * streetDispersion;
    }
    if (
      streetHigh != null &&
      streetLow != null &&
      Number.isFinite(streetHigh) &&
      Number.isFinite(streetLow) &&
      streetHigh > streetLow
    ) {
      return (streetHigh - streetLow) / 2;
    }
    return null;
  }, [streetMean, streetDispersion, streetHigh, streetLow]);

  // ─── Distribution overlay data (one shared x-grid) ──────────────────────
  // Resample all three curves onto a common grid so they overlay on one price
  // axis. Each series is normalized to a comparable peak height (1.0) so the
  // SHAPES compare — the y-axis is hidden (it's a density overlay, not a count).
  const overlay = useMemo(() => {
    const dist = distribution;
    const kx = dist?.kde?.x ?? [];
    const ky = dist?.kde?.y ?? [];
    const haveDawo = kx.length > 1 && kx.length === ky.length;

    // Spread for the "You" curve: borrow Dawo's p10..p90 width (or fall back
    // to ~18% of the centre when Dawo has no distribution).
    const youSpread =
      haveDawo && dist
        ? Math.max(1, (dist.p90 - dist.p10) / 2.56) // p10..p90 ≈ ±1.28σ
        : yourView?.expected != null
          ? Math.abs(yourView.expected) * 0.18
          : 0;
    const youFn = hasYou ? youDistribution(yourView?.expected ?? null, youSpread) : null;
    const streetFn =
      streetMean != null && streetSigma != null
        ? (x: number) => gauss(x, streetMean, streetSigma)
        : null;

    // Build the x-domain from whatever curves exist.
    const candidates: number[] = [];
    if (haveDawo) candidates.push(kx[0], kx[kx.length - 1]);
    if (streetMean != null && streetSigma != null) {
      candidates.push(streetMean - 3 * streetSigma, streetMean + 3 * streetSigma);
    }
    if (youFn && yourView?.expected != null) {
      candidates.push(yourView.expected - 3 * youSpread, yourView.expected + 3 * youSpread);
    }
    if (typeof currentPrice === "number") candidates.push(currentPrice);
    if (candidates.length === 0) return null;
    const xMin = Math.max(0, Math.min(...candidates));
    const xMax = Math.max(...candidates);
    if (!(xMax > xMin)) return null;

    const STEPS = 96;
    const step = (xMax - xMin) / STEPS;
    const rows: {
      x: number;
      dawo: number | null;
      street: number | null;
      you: number | null;
    }[] = [];
    let dawoMax = 0;
    let streetMax = 0;
    let youMax = 0;
    for (let i = 0; i <= STEPS; i++) {
      const x = xMin + i * step;
      const d = haveDawo ? interpKde(kx, ky, x) : 0;
      const s = streetFn ? streetFn(x) : 0;
      const y = youFn ? youFn(x) : 0;
      if (d > dawoMax) dawoMax = d;
      if (s > streetMax) streetMax = s;
      if (y > youMax) youMax = y;
      rows.push({ x, dawo: haveDawo ? d : null, street: streetFn ? s : null, you: youFn ? y : null });
    }
    // Normalize each series to a 0..1 peak so the shapes are comparable.
    const norm = rows.map((r) => ({
      x: r.x,
      dawo: r.dawo != null && dawoMax > 0 ? r.dawo / dawoMax : null,
      street: r.street != null && streetMax > 0 ? r.street / streetMax : null,
      you: r.you != null && youMax > 0 ? r.you / youMax : null,
    }));
    return { rows: norm, xMin, xMax, haveDawo, haveStreet: Boolean(streetFn), haveYou: Boolean(youFn) };
  }, [distribution, streetMean, streetSigma, hasYou, yourView?.expected, currentPrice]);

  // ─── Target ladder rows (reuse FootballFieldChart) ──────────────────────
  const ladderRows: FootballFieldMethod[] = useMemo(() => {
    const out: FootballFieldMethod[] = [];
    if (streetLow != null && streetHigh != null && streetHigh > streetLow) {
      out.push({ name: "Street (analyst targets)", low: streetLow, high: streetHigh, confidence: "medium" });
    } else if (streetMean != null) {
      out.push({ name: "Street (consensus PT)", low: streetMean, high: streetMean, confidence: "medium" });
    }
    if (targetLow != null && targetHigh != null && targetHigh > targetLow) {
      out.push({ name: "Dawo (bear → bull)", low: targetLow, high: targetHigh, confidence: "high" });
    }
    if (hasYou && yourView?.expected != null) {
      // Single-point "You" rendered as a hairline span so it shows on the field.
      const yv = yourView.expected;
      out.push({ name: "Your view", low: yv * 0.99, high: yv * 1.01, confidence: "low" });
    }
    return out;
  }, [streetLow, streetHigh, streetMean, targetLow, targetHigh, hasYou, yourView?.expected]);

  // ─── Divergence callout ─────────────────────────────────────────────────
  const divergencePct: number | null = useMemo(() => {
    if (dawoBase == null || streetMean == null || !(Math.abs(streetMean) > 0)) return null;
    return ((dawoBase - streetMean) / streetMean) * 100;
  }, [dawoBase, streetMean]);

  // Nothing comparable to show → render nothing (legacy/ETF/stale rows).
  const haveAnything =
    (overlay && (overlay.haveDawo || overlay.haveStreet)) || ladderRows.length > 0;
  if (!haveAnything) return null;

  const changed: AssumptionDiff[] = yourView?.changed || [];

  // Legend rows — only the series that actually render.
  const legend: { key: "you" | "dawo" | "street"; label: string; color: string; note?: string }[] = [];
  legend.push({ key: "dawo", label: "Dawo", color: cc.seriesPrimary });
  if (overlay?.haveStreet || streetMean != null) {
    legend.push({ key: "street", label: "Street", color: cc.seriesInfo, note: "approx. band" });
  }
  if (hasYou) {
    legend.push({ key: "you", label: "You", color: cc.seriesWarning, note: "approx." });
  }

  return (
    <div className="rd-motion" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* Header + view toggle */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          flexWrap: "wrap",
          justifyContent: "space-between",
        }}
      >
        <SectionHeader
          title={compact ? "Your view vs Dawo" : "You · Dawo · Street"}
          hint={
            compact
              ? "Your repriced 12-month distribution against Dawo's — edit the model below to reshape the You curve"
              : "Three 12-month views on one price axis — variant perception made concrete"
          }
        />
        <div
          role="tablist"
          aria-label="Comparison view"
          style={{
            display: "inline-flex",
            gap: 2,
            padding: 2,
            background: "var(--card2, var(--card))",
            border: "1px solid var(--border)",
            borderRadius: 8,
          }}
        >
          {([
            ["distribution", "Distribution"],
            ["ladder", "Target ladder"],
          ] as const).map(([key, label]) => {
            const active = view === key;
            return (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setView(key)}
                style={{
                  fontSize: "0.7rem",
                  fontWeight: 600,
                  fontFamily: "inherit",
                  padding: "4px 10px",
                  borderRadius: 6,
                  cursor: "pointer",
                  border: "1px solid transparent",
                  background: active ? "var(--accent-bg)" : "transparent",
                  color: active ? "var(--accent)" : "var(--muted)",
                  borderColor: active ? "var(--accent-border, transparent)" : "transparent",
                  transition: "background 0.12s, color 0.12s",
                }}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Divergence callout — Dawo vs the Street, made numeric. (Dropped in the
          Lab's compact pin — it lives in the Brief / Street.) */}
      {!compact && divergencePct != null && Number.isFinite(divergencePct) && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 4,
            padding: "10px 12px",
            background: "var(--bg-inset, var(--card))",
            border: "1px solid var(--border)",
            borderLeft: `2px solid ${
              Math.abs(divergencePct) < 1
                ? "var(--border-strong, var(--border))"
                : divergencePct >= 0
                  ? "var(--tone-good)"
                  : "var(--tone-bad)"
            }`,
            borderRadius: 6,
          }}
        >
          <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
            {Math.abs(divergencePct) < 1 ? (
              <>
                Dawo's fair value is <strong className="rd-num">in line with the Street</strong>{" "}
                (
                <span className="rd-num">{fmtPrice(dawoBase)}</span> vs{" "}
                <span className="rd-num">{fmtPrice(streetMean)}</span>).
              </>
            ) : (
              <>
                Dawo sees{" "}
                <strong
                  className="rd-num"
                  style={{ color: divergencePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}
                >
                  {divergencePct >= 0 ? "+" : ""}
                  {divergencePct.toFixed(0)}%
                </strong>{" "}
                {divergencePct >= 0 ? "upside" : "downside"} vs the Street —{" "}
                fair value <span className="rd-num">{fmtPrice(dawoBase)}</span> against a{" "}
                consensus target of <span className="rd-num">{fmtPrice(streetMean)}</span>.
              </>
            )}
          </div>
          {variantPerception && (
            <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.5 }}>
              {variantPerception}
            </div>
          )}
        </div>
      )}

      {/* Legend */}
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: "0.72rem", color: NEUTRAL_INK }}>
        {legend.map((l) => (
          <span key={l.key} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span aria-hidden style={{ width: 14, height: 3, borderRadius: 2, background: l.color }} />
            <span style={{ color: "var(--text)", fontWeight: 600 }}>{l.label}</span>
            {l.note && <span style={{ color: "var(--muted)" }}>· {l.note}</span>}
          </span>
        ))}
      </div>

      {/* ── DISTRIBUTION OVERLAY (default) ── */}
      {view === "distribution" && overlay && (
        <div
          style={{
            background: "var(--card, #16181c)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 10,
            padding: "14px 16px 8px",
          }}
        >
          <div style={{ width: "100%", height: isMobile ? 190 : 230 }}>
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={overlay.rows} margin={{ top: 18, right: 18, left: 18, bottom: 8 }}>
                <XAxis
                  dataKey="x"
                  type="number"
                  domain={[overlay.xMin, overlay.xMax]}
                  tickFormatter={(v: number) => fmtPrice(v)}
                  tick={{ fontSize: 11, fill: cc.axis }}
                  axisLine={{ stroke: cc.grid }}
                  tickLine={{ stroke: cc.grid }}
                />
                <YAxis hide domain={[0, 1.05]} />
                <Tooltip
                  contentStyle={{
                    background: "var(--card2, var(--card))",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    fontSize: 12,
                    padding: "6px 10px",
                    boxShadow: "var(--elev-2)",
                    color: "var(--text)",
                  }}
                  itemStyle={{ color: "var(--text)" }}
                  formatter={() => ["", ""]}
                  labelFormatter={(label: any) => fmtPrice(Number(label))}
                />

                {overlay.haveDawo && (
                  <Area
                    type="monotone"
                    dataKey="dawo"
                    name="Dawo"
                    stroke={cc.seriesPrimary}
                    strokeWidth={2}
                    fill={cc.seriesPrimary}
                    fillOpacity={0.16}
                    isAnimationActive={false}
                    connectNulls={false}
                  />
                )}
                {overlay.haveStreet && (
                  <Area
                    type="monotone"
                    dataKey="street"
                    name="Street"
                    stroke={cc.seriesInfo}
                    strokeWidth={1.6}
                    strokeDasharray="5 3"
                    fill={cc.seriesInfo}
                    fillOpacity={0.07}
                    isAnimationActive={false}
                    connectNulls={false}
                  />
                )}
                {overlay.haveYou && (
                  <Area
                    type="monotone"
                    dataKey="you"
                    name="You"
                    stroke={cc.seriesWarning}
                    strokeWidth={1.6}
                    strokeDasharray="2 3"
                    fill={cc.seriesWarning}
                    fillOpacity={0.07}
                    isAnimationActive={false}
                    connectNulls={false}
                  />
                )}

                {typeof currentPrice === "number" && (
                  <ReferenceLine
                    x={currentPrice}
                    stroke={cc.referenceLine}
                    strokeWidth={1.2}
                    strokeDasharray="4 3"
                    label={{
                      value: `Now ${fmtPrice(currentPrice)}`,
                      position: "insideBottomRight",
                      fontSize: 10,
                      fill: cc.axis,
                    }}
                  />
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>

          <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5, marginTop: 4 }}>
            {overlay.haveDawo && (
              <>
                Dawo's curve is the{" "}
                {distribution?.samples_count
                  ? `${distribution.samples_count.toLocaleString()}-sample `
                  : ""}
                Monte Carlo over our scenario assumptions.{" "}
              </>
            )}
            {overlay.haveStreet && (
              <>
                The Street curve is an approximate band around the analyst sample (consensus target
                ± dispersion){hasYou ? "" : "."}
              </>
            )}
            {hasYou && (
              <>
                {overlay.haveStreet ? "; " : ""}"You" is a client-side approximation of where your
                edits move the centre of mass — not a re-run simulation. The exact point estimates
                are in the target-ladder view.
              </>
            )}
          </div>
        </div>
      )}

      {/* ── TARGET LADDER (toggle) ── */}
      {view === "ladder" && (
        <FootballFieldChart methods={ladderRows} currentPrice={currentPrice ?? undefined} />
      )}

      {/* ── WHY YOU DIFFER (only with edits) — reuses YourViewCard.summarizeDrivers.
          Dropped in the Lab's compact pin (the full detail sits below the controls). ── */}
      {!compact && hasYou && changed.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <button
            type="button"
            onClick={() => setWhyOpen((o) => !o)}
            style={{
              alignSelf: "flex-start",
              fontSize: "0.72rem",
              fontWeight: 600,
              color: "var(--text-2, var(--muted))",
              background: "transparent",
              border: "none",
              padding: 0,
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            {whyOpen ? "Hide why you differ ▴" : `Why you differ — ${summarizeDrivers(changed)} ▾`}
          </button>
          {whyOpen && (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th
                    style={{
                      fontWeight: 600,
                      padding: "4px 0",
                      fontSize: "0.62rem",
                      textTransform: "uppercase",
                      letterSpacing: "0.04em",
                    }}
                  >
                    Input
                  </th>
                  <th
                    style={{
                      fontWeight: 600,
                      padding: "4px 8px",
                      textAlign: "right",
                      fontSize: "0.62rem",
                      textTransform: "uppercase",
                    }}
                  >
                    Dawo
                  </th>
                  <th
                    style={{
                      fontWeight: 600,
                      padding: "4px 0",
                      textAlign: "right",
                      fontSize: "0.62rem",
                      textTransform: "uppercase",
                    }}
                  >
                    You
                  </th>
                </tr>
              </thead>
              <tbody>
                {changed.map((d) => {
                  const c =
                    d.direction === "higher"
                      ? "var(--tone-good)"
                      : d.direction === "lower"
                        ? "var(--tone-bad)"
                        : "var(--text)";
                  const fmtVal = (v: number | null | undefined): string => {
                    if (v == null || !Number.isFinite(v)) return "—";
                    if (d.is_pct) return `${(v * 100).toFixed(1)}%`;
                    return `${v.toFixed(v < 100 ? 1 : 0)}${v < 100 ? "×" : ""}`;
                  };
                  return (
                    <tr key={d.key} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                      <td style={{ padding: "4px 0", color: "var(--text-2)" }}>{d.label}</td>
                      <td
                        className="rd-num"
                        style={{
                          padding: "4px 8px",
                          textAlign: "right",
                          color: "var(--text-2)",
                          fontVariantNumeric: "tabular-nums",
                        }}
                      >
                        {fmtVal(d.analyst_value)}
                      </td>
                      <td
                        className="rd-num"
                        style={{
                          padding: "4px 0",
                          textAlign: "right",
                          color: c,
                          fontWeight: 600,
                          fontVariantNumeric: "tabular-nums",
                        }}
                      >
                        {d.direction === "higher" ? "↑ " : d.direction === "lower" ? "↓ " : ""}
                        {fmtVal(d.your_value)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
