"use client";

/**
 * Probability-distribution-over-price for the opportunity card.
 *
 * Replaces the old segmented ScenarioBar (which sized segments by probability
 * but laid them out by scenario order, hiding the actual price spread/skew).
 * Here the x-axis IS price: the three LA scenarios (bear/base/bull) are placed
 * at their dollar targets, their probabilities drive the curve height, and a
 * dashed line marks the current price — so the card shows *where the
 * probability mass sits across price* and how skewed the risk/reward is.
 *
 * Returns null unless both scenario_probabilities and per_scenario_blended_prices
 * are present and valid (same contract as ScenarioBar).
 */

import { useId } from "react";
import type { ScenarioProbabilities, PerScenarioBlendedPrices } from "@/lib/types";
import type { PriceDistribution } from "@/lib/symbolTypes";

type Props = {
  probabilities?: ScenarioProbabilities | null;
  prices?: PerScenarioBlendedPrices | null;
  /** Server-computed Monte-Carlo KDE — when present, the card plots the SAME
   *  density curve as the Valuation tab (instead of the 3-point fallback). */
  distribution?: PriceDistribution | null;
  currentPrice?: number | null;
  formatPrice?: (v: number) => string;
};

const DEFAULT_FMT = (v: number) => `$${v.toFixed(v < 10 ? 2 : 0)}`;
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

// Catmull-Rom → cubic-bezier smoothing through the points.
function smooth(p: [number, number][]): string {
  if (p.length < 2) return "";
  let d = `M ${p[0][0]},${p[0][1]}`;
  for (let i = 0; i < p.length - 1; i++) {
    const p0 = p[i - 1] || p[i];
    const p1 = p[i];
    const p2 = p[i + 1];
    const p3 = p[i + 2] || p2;
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = p1[1] + (p2[1] - p0[1]) / 6;
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = p2[1] - (p3[1] - p1[1]) / 6;
    d += ` C ${c1x},${c1y} ${c2x},${c2y} ${p2[0]},${p2[1]}`;
  }
  return d;
}

export function ScenarioDistribution({ probabilities, prices, distribution, currentPrice, formatPrice = DEFAULT_FMT }: Props) {
  const gid = useId();
  if (!probabilities || !prices) return null;
  const { bull: pb, base: pba, bear: pbe } = probabilities;
  const { bull: bullP, base: baseP, bear: bearP } = prices;
  if (![pb, pba, pbe, bullP, baseP, bearP].every(isNum)) return null;
  const sum = pb + pba + pbe;
  if (sum < 0.95 || sum > 1.05) return null;

  const W = 240, H = 42, PADX = 6, BASE = H - 4, TOP = 5;

  // Prefer the server-computed Monte-Carlo KDE (the exact data the Valuation
  // tab plots) so the card's shape matches the deep-dive. Legacy rows without
  // price_distribution fall back to a 3-point smoothed curve through the
  // bear/base/bull anchors.
  const kde = distribution?.kde;
  const haveKde = !!(
    kde && Array.isArray(kde.x) && Array.isArray(kde.y) &&
    kde.x.length >= 2 && kde.x.length === kde.y.length &&
    kde.x.every(isNum) && kde.y.every(isNum)
  );

  const domainXs = haveKde ? kde!.x : [bearP, baseP, bullP];
  let lo = Math.min(...domainXs);
  let hi = Math.max(...domainXs);
  if (isNum(currentPrice)) { lo = Math.min(lo, currentPrice); hi = Math.max(hi, currentPrice); }
  const span = hi - lo || 1;
  const d0 = lo - span * 0.06;
  const d1 = hi + span * 0.06;
  const x = (price: number) => PADX + ((price - d0) / (d1 - d0)) * (W - 2 * PADX);

  let curve: [number, number][];
  if (haveKde) {
    const maxY = Math.max(...kde!.y) || 1;
    const yk = (dens: number) => BASE - (dens / maxY) * (BASE - TOP);
    curve = [
      [x(d0), BASE],
      ...kde!.x.map((px, i) => [x(px), yk(kde!.y[i])] as [number, number]),
      [x(d1), BASE],
    ];
  } else {
    const maxP = Math.max(pb, pba, pbe) || 1;
    const y = (prob: number) => BASE - (prob / maxP) * (BASE - TOP);
    const peaks = [
      { price: bearP, prob: pbe },
      { price: baseP, prob: pba },
      { price: bullP, prob: pb },
    ].sort((a, b) => a.price - b.price);
    curve = [
      [x(d0), BASE],
      ...peaks.map((p) => [x(p.price), y(p.prob)] as [number, number]),
      [x(d1), BASE],
    ];
  }
  const area = `${smooth(curve)} Z`;
  const cp = currentPrice ?? null;
  const cx = cp != null ? x(cp) : null;
  const pct = (v: number) => Math.round(v * 100);

  // Gradient: red on left, narrow amber band at current price, green on right.
  const cpFrac = cp != null ? (x(cp) - PADX) / (W - 2 * PADX) : 0.5;
  const cpVal = Math.max(5, Math.min(95, cpFrac * 100));
  const bandL = `${Math.max(2, cpVal - 4).toFixed(0)}%`;
  const bandC = `${cpVal.toFixed(0)}%`;
  const bandR = `${Math.min(98, cpVal + 4).toFixed(0)}%`;

  return (
    <div style={{ margin: "8px 0" }}>
      <svg viewBox={`0 0 ${W} ${H + 12}`} width="100%" height={H + 12} preserveAspectRatio="none"
        style={{ display: "block", overflow: "visible" }}>
        <defs>
          <linearGradient id={gid} x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" style={{ stopColor: "var(--tone-bad, #f87171)" }} stopOpacity="0.32" />
            <stop offset={bandL} style={{ stopColor: "var(--tone-bad, #f87171)" }} stopOpacity="0.25" />
            <stop offset={bandC} style={{ stopColor: "var(--tone-warn, #fbbf24)" }} stopOpacity="0.18" />
            <stop offset={bandR} style={{ stopColor: "var(--tone-good, #4ade80)" }} stopOpacity="0.25" />
            <stop offset="100%" style={{ stopColor: "var(--tone-good, #4ade80)" }} stopOpacity="0.32" />
          </linearGradient>
        </defs>
        <path d={area} fill={`url(#${gid})`} stroke="rgba(148,163,184,0.5)" strokeWidth="0.75" />
        {cx != null && (
          <>
            <line x1={cx} y1={TOP - 3} x2={cx} y2={BASE} stroke="var(--text)" strokeWidth="1.2"
              strokeDasharray="2 2" opacity="0.55" />
            <text x={cx} y={BASE + 10} textAnchor="middle" fill="var(--text)" fontSize="7" fontWeight="600" opacity="0.7">
              Now {formatPrice(cp!)}
            </text>
          </>
        )}
      </svg>
      {/* Scenario legend: bear=red, base=black, bull=green */}
      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 3, fontSize: "0.64rem", fontWeight: 600 }}>
        <span style={{ color: "var(--tone-bad, #f87171)" }}>Bear {formatPrice(bearP)} · {pct(pbe)}%</span>
        <span style={{ color: "var(--text)" }}>Base {formatPrice(baseP)} · {pct(pba)}%</span>
        <span style={{ color: "var(--tone-good, #4ade80)" }}>Bull {formatPrice(bullP)} · {pct(pb)}%</span>
      </div>
    </div>
  );
}
