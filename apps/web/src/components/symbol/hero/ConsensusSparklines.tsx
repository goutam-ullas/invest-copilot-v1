"use client";

/**
 * ConsensusSparklines — three compact 12-month trend visuals for the Hero.
 *
 * Surfaces the historical sell-side migration data ABOVE the fold so
 * users see what the Street has been doing on this name without
 * scrolling to the Valuation tab. Each panel:
 *
 *   1. Target $   — line of target_mean with a shaded high/low band
 *   2. Consensus  — line of consensus_rating (1-5 scale) with current label chip
 *   3. Buy share  — area chart of (strong_buy + buy) / total
 *
 * Click any panel → navigates to #symbol/{SYM}/valuation so users can
 * drill into the full ConsensusTrendPanel.
 *
 * Hidden entirely when fewer than 3 history rows are present (sparse
 * coverage). Pure inline SVG; no chart library.
 */

import type { ConsensusTrendRatingFullRow } from "@/lib/client";
import { streetRatingLabel } from "@/lib/signals";
import { useFormat } from "@/lib/useFormat";

type Props = {
  symbol: string;
  history: ConsensusTrendRatingFullRow[];
};

const PANEL_W = 220;
const PANEL_H = 64;
const CHART_W = PANEL_W - 12;
const CHART_H = 26;
const CHART_X = 6;
const CHART_Y = 30;

function consensusColor(rating: number | null): string {
  if (rating == null) return "var(--muted)";
  if (rating >= 3.5) return "var(--tone-good)";
  if (rating >= 2.5) return "var(--muted)";
  return "var(--tone-bad)";
}

function pathFromPoints(xs: number[], ys: number[]): string {
  if (xs.length === 0) return "";
  let d = `M ${xs[0]} ${ys[0]}`;
  for (let i = 1; i < xs.length; i++) d += ` L ${xs[i]} ${ys[i]}`;
  return d;
}

export function ConsensusSparklines({ symbol, history }: Props) {
  const { fmtC } = useFormat();
  if (!history || history.length < 3) return null;

  // Derive the three series and current values.
  const tmSeries: number[] = [];
  const tlSeries: number[] = [];
  const thSeries: number[] = [];
  const crSeries: number[] = [];
  const buyShareSeries: number[] = [];
  for (const row of history) {
    tmSeries.push(row.target_mean ?? NaN);
    tlSeries.push(row.target_low ?? NaN);
    thSeries.push(row.target_high ?? NaN);
    crSeries.push(row.consensus_rating ?? NaN);
    const total = row.strong_buy + row.buy + row.hold + row.sell + row.strong_sell;
    buyShareSeries.push(total > 0 ? (row.strong_buy + row.buy) / total : NaN);
  }

  const latest = history[history.length - 1];
  const earliest = history[0];

  // Helpers.
  const validNumbers = (arr: number[]) => arr.filter((v) => Number.isFinite(v));
  const xStep = history.length > 1 ? CHART_W / (history.length - 1) : CHART_W;

  // Build x positions for each row index.
  const xs = history.map((_, i) => CHART_X + i * xStep);

  // Scale helper.
  function scaleY(values: number[], range: [number, number] | null = null): {
    ys: number[];
    yMin: number;
    yMax: number;
  } {
    const valid = validNumbers(values);
    if (valid.length === 0) return { ys: values.map(() => NaN), yMin: 0, yMax: 1 };
    const yMin = range ? range[0] : Math.min(...valid);
    const yMax = range ? range[1] : Math.max(...valid);
    const span = yMax - yMin || 1;
    const ys = values.map((v) =>
      Number.isFinite(v) ? CHART_Y + CHART_H - ((v - yMin) / span) * CHART_H : NaN,
    );
    return { ys, yMin, yMax };
  }

  const onClick = () => {
    try {
      const hash = `#symbol/${symbol.toUpperCase()}/valuation`;
      if (window.location.hash !== hash) window.location.hash = hash;
    } catch {
      /* no-op */
    }
  };

  // ── Panel 1: Target $ ──────────────────────────────────────────────
  const haveTargets = validNumbers(tmSeries).length >= 2;
  let targetSvg: React.ReactNode = null;
  if (haveTargets) {
    // Scale across mean + high + low so the shaded band fits.
    const allTargetVals = [
      ...validNumbers(tmSeries),
      ...validNumbers(tlSeries),
      ...validNumbers(thSeries),
    ];
    const lo = Math.min(...allTargetVals);
    const hi = Math.max(...allTargetVals);
    const range: [number, number] = [lo, hi];
    const { ys: tmYs } = scaleY(tmSeries, range);
    const { ys: tlYs } = scaleY(tlSeries, range);
    const { ys: thYs } = scaleY(thSeries, range);

    // Build the high/low band polygon if both series are populated for at
    // least one row each.
    const haveBand = validNumbers(tlYs).length >= 2 && validNumbers(thYs).length >= 2;
    let bandPath: string | null = null;
    if (haveBand) {
      // Top edge L→R from highs, bottom edge R→L from lows. Skip rows
      // where either is NaN (gracefully drops to line-only there).
      const topPoints: [number, number][] = [];
      const bottomPoints: [number, number][] = [];
      for (let i = 0; i < xs.length; i++) {
        if (Number.isFinite(thYs[i])) topPoints.push([xs[i], thYs[i]]);
        if (Number.isFinite(tlYs[i])) bottomPoints.push([xs[i], tlYs[i]]);
      }
      if (topPoints.length >= 2 && bottomPoints.length >= 2) {
        bottomPoints.reverse();
        const pts = [...topPoints, ...bottomPoints];
        bandPath = `M ${pts[0][0]} ${pts[0][1]}` + pts.slice(1).map((p) => ` L ${p[0]} ${p[1]}`).join("") + " Z";
      }
    }

    const meanPath = pathFromPoints(
      xs.filter((_, i) => Number.isFinite(tmYs[i])),
      tmYs.filter((v) => Number.isFinite(v)),
    );

    targetSvg = (
      <>
        {bandPath && (
          <path d={bandPath} fill="rgba(26,143,212,0.14)" stroke="none" />
        )}
        <path d={meanPath} fill="none" stroke="var(--accent, #1A8FD4)" strokeWidth={1.5} />
      </>
    );
  }

  // ── Panel 2: Consensus ─────────────────────────────────────────────
  const haveConsensus = validNumbers(crSeries).length >= 2;
  let consensusSvg: React.ReactNode = null;
  if (haveConsensus) {
    const { ys } = scaleY(crSeries, [1.0, 5.0]);
    const path = pathFromPoints(
      xs.filter((_, i) => Number.isFinite(ys[i])),
      ys.filter((v) => Number.isFinite(v)),
    );
    consensusSvg = (
      <path d={path} fill="none" stroke={consensusColor(latest.consensus_rating)} strokeWidth={1.5} />
    );
  }

  // ── Panel 3: Buy share ─────────────────────────────────────────────
  const haveBuyShare = validNumbers(buyShareSeries).length >= 2;
  let buyShareSvg: React.ReactNode = null;
  if (haveBuyShare) {
    const { ys } = scaleY(buyShareSeries, [0, 1]);
    const validIdx = ys
      .map((y, i) => (Number.isFinite(y) ? i : -1))
      .filter((i) => i >= 0);
    if (validIdx.length >= 2) {
      const xsV = validIdx.map((i) => xs[i]);
      const ysV = validIdx.map((i) => ys[i]);
      const linePath = pathFromPoints(xsV, ysV);
      // Area path = line + downward stroke back to baseline.
      const areaPath =
        linePath +
        ` L ${xsV[xsV.length - 1]} ${CHART_Y + CHART_H} L ${xsV[0]} ${CHART_Y + CHART_H} Z`;
      buyShareSvg = (
        <>
          <path d={areaPath} fill="rgba(34,197,94,0.15)" stroke="none" />
          <path d={linePath} fill="none" stroke="var(--tone-good)" strokeWidth={1.5} />
        </>
      );
    }
  }

  // Latest values for the header lines.
  const latestTargetStr = latest.target_mean != null ? fmtC(latest.target_mean) : null;
  const latestConsensusLabel = streetRatingLabel(latest.consensus_rating).toUpperCase();
  const latestBuyTotal =
    latest.strong_buy + latest.buy + latest.hold + latest.sell + latest.strong_sell;
  const latestBuyShare =
    latestBuyTotal > 0 ? (latest.strong_buy + latest.buy) / latestBuyTotal : null;

  // Range hints (under each sparkline).
  const targetEarliest = earliest.target_mean != null ? fmtC(earliest.target_mean) : "—";
  const buyShareEarliest =
    earliest.strong_buy + earliest.buy + earliest.hold + earliest.sell + earliest.strong_sell > 0
      ? `${Math.round(((earliest.strong_buy + earliest.buy) / (earliest.strong_buy + earliest.buy + earliest.hold + earliest.sell + earliest.strong_sell)) * 100)}%`
      : "—";

  const Panel = ({
    title,
    primary,
    primaryColor,
    secondary,
    children,
    tooltip,
  }: {
    title: string;
    primary: string;
    primaryColor?: string;
    secondary: string;
    children: React.ReactNode;
    tooltip?: string;
  }) => (
    <button
      type="button"
      onClick={onClick}
      title={tooltip || "Open Valuation → Street consensus"}
      style={{
        flex: "0 1 auto",
        width: PANEL_W,
        height: PANEL_H,
        padding: 0,
        background: "transparent",
        border: "1px solid var(--border)",
        borderRadius: 8,
        cursor: "pointer",
        textAlign: "left",
        color: "inherit",
        display: "block",
        position: "relative",
      }}
    >
      <div style={{ padding: "6px 8px 0", display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <span style={{ fontSize: "0.6rem", color: "var(--muted)", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase" }}>
          {title}
        </span>
        <span style={{ fontSize: "0.62rem", color: "var(--muted)", opacity: 0.7 }}>12mo</span>
      </div>
      <div style={{ padding: "0 8px", display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <span style={{ fontSize: "0.78rem", fontWeight: 700, color: primaryColor || "var(--text)" }}>
          {primary}
        </span>
        <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{secondary}</span>
      </div>
      <svg viewBox={`0 0 ${PANEL_W} ${PANEL_H}`} width="100%" height={PANEL_H - 2} style={{ display: "block" }}>
        {children}
      </svg>
    </button>
  );

  return (
    <div
      style={{
        display: "flex",
        gap: 8,
        flexWrap: "wrap",
        margin: "10px 0 0",
      }}
    >
      <Panel
        title="Target"
        primary={latestTargetStr || "—"}
        secondary={`from ${targetEarliest}`}
        tooltip={`Analyst consensus target ${latestTargetStr || "—"}; 12mo ago ${targetEarliest}. Click for full history.`}
      >
        {targetSvg}
      </Panel>

      <Panel
        title="Consensus"
        primary={latestConsensusLabel}
        primaryColor={consensusColor(latest.consensus_rating)}
        secondary={
          latest.consensus_rating != null
            ? `${latest.consensus_rating.toFixed(1)} / 5.0`
            : ""
        }
        tooltip={`Current consensus: ${latestConsensusLabel}${latest.consensus_rating != null ? ` (${latest.consensus_rating.toFixed(2)}/5.0)` : ""}. Click for full history.`}
      >
        {consensusSvg}
      </Panel>

      <Panel
        title="Buy share"
        primary={latestBuyShare != null ? `${Math.round(latestBuyShare * 100)}%` : "—"}
        primaryColor="var(--tone-good)"
        secondary={`from ${buyShareEarliest}`}
        tooltip={`Buy + Strong Buy share of analyst ratings. Click for full bucket history.`}
      >
        {buyShareSvg}
      </Panel>
    </div>
  );
}
