/**
 * captionHelpers — Phase J (2026-05-16). One-line data-derived
 * subtitles for the 11 Quality-tab charts. Each helper consumes the
 * same row shape its chart receives and returns a single sentence
 * interpreting the dominant pattern (compounding, compression,
 * inflection, concentration, etc).
 *
 * Design rules:
 *   - Deterministic. No LLM. Always fresh; no cache to manage.
 *   - Returns "" when data is too thin / patterns are ambiguous —
 *     SectionHeader treats empty string as no-caption.
 *   - Never tone words. Describes the pattern, not whether it's good
 *     or bad. The LA narrative (Phase G) handles cross-cut framing;
 *     these captions are per-chart.
 *   - 60-110 chars target. One short sentence.
 */

import type { ConsolidatedFinancialsRow, SegmentHistory, CompanySegmentRow } from "@/lib/symbolTypes";

// ─────────────────────────────────────────────────────────────────
// Number formatting (shared, mirrors the chart-component formatters)
// ─────────────────────────────────────────────────────────────────

function fmtB(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "n/a";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(0)}M`;
  return `${sign}$${abs.toFixed(0)}`;
}

function pctChange(first: number | null | undefined, last: number | null | undefined): number | null {
  if (first == null || last == null || !first) return null;
  return ((last - first) / Math.abs(first)) * 100;
}

function cagr(first: number | null | undefined, last: number | null | undefined, years: number): number | null {
  if (first == null || last == null || first <= 0 || years <= 0) return null;
  return (Math.pow(last / first, 1 / years) - 1) * 100;
}

function safeMargin(num: number | null | undefined, den: number | null | undefined): number | null {
  if (num == null || den == null || !den) return null;
  const v = (num / den) * 100;
  return v > 100 || v < -100 ? null : v;
}

function signedPct(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
}

function signedBps(deltaPct: number): string {
  const bps = Math.round(deltaPct * 100);
  return `${bps >= 0 ? "+" : ""}${bps}bps`;
}

// ─────────────────────────────────────────────────────────────────
// Trajectory charts (Phase A + B)
// ─────────────────────────────────────────────────────────────────

/**
 * FinancialsTrajectoryChart caption.
 * Compares revenue growth vs OI growth → operating leverage / compression.
 */
export function revenueOpNiCaption(rows: ConsolidatedFinancialsRow[]): string {
  if (rows.length < 2) return "";
  const first = rows[0];
  const last = rows[rows.length - 1];
  const years = (last.fy ?? 0) - (first.fy ?? 0);
  if (years < 1) return "";

  const revGrowth = cagr(first.revenue, last.revenue, years);
  const opGrowth = cagr(first.operating_income, last.operating_income, years);

  if (revGrowth == null) return "";
  if (opGrowth == null) {
    return `Revenue compounded ${signedPct(revGrowth)} over ${years}y`;
  }
  const gap = opGrowth - revGrowth;
  // Tag if there's clear leverage or compression
  if (gap >= 5) {
    return `Revenue +${revGrowth.toFixed(1)}% CAGR over ${years}y; OI grew faster at +${opGrowth.toFixed(1)}% — operating leverage`;
  }
  if (gap <= -5) {
    return `Revenue +${revGrowth.toFixed(1)}% CAGR over ${years}y but OI grew slower at ${signedPct(opGrowth)} — margin compression`;
  }
  return `Revenue +${revGrowth.toFixed(1)}% / OI ${signedPct(opGrowth)} CAGR over ${years}y`;
}

/**
 * MarginsTrajectoryChart caption.
 * Operating margin expansion / compression — the most-watched signal.
 */
export function marginsCaption(rows: ConsolidatedFinancialsRow[]): string {
  if (rows.length < 2) return "";
  const first = rows[0];
  const last = rows[rows.length - 1];
  const opFirst = safeMargin(first.operating_income, first.revenue);
  const opLast = safeMargin(last.operating_income, last.revenue);
  if (opFirst == null || opLast == null) return "";

  const delta = opLast - opFirst;
  const years = (last.fy ?? 0) - (first.fy ?? 0);
  if (Math.abs(delta) >= 1) {
    return `Operating margin ${opFirst.toFixed(0)}% → ${opLast.toFixed(0)}% (${signedBps(delta)}) over ${years}y`;
  }
  return `Operating margin steady at ${opLast.toFixed(0)}% (${signedBps(delta)} over ${years}y)`;
}

/**
 * FCFTrajectoryChart caption.
 * Tags compression (capex absorption), expansion, or conversion strength.
 */
export function fcfCaption(rows: ConsolidatedFinancialsRow[]): string {
  if (rows.length < 2) return "";
  const first = rows[0];
  const last = rows[rows.length - 1];
  if (first.fcf == null || last.fcf == null) return "";

  const fcfChange = pctChange(first.fcf, last.fcf);
  if (fcfChange == null) return "";

  // Compression scenario: capex acceleration overwhelming OCF growth
  if (last.fcf > 0 && first.fcf > 0 && fcfChange < -20) {
    if (last.op_cash_flow != null && last.capex != null && last.revenue) {
      const capexPct = (last.capex / last.revenue) * 100;
      return `FCF ${fmtB(first.fcf)} → ${fmtB(last.fcf)} as capex hit ${capexPct.toFixed(0)}% of revenue`;
    }
    return `FCF compressed ${fmtB(first.fcf)} → ${fmtB(last.fcf)}`;
  }

  // Conversion ratio framing when net income data is present
  if (last.net_income != null && last.net_income > 0) {
    const conv = (last.fcf / last.net_income) * 100;
    if (conv >= 100) {
      return `FCF ${signedPct(fcfChange)} to ${fmtB(last.fcf)}; ${conv.toFixed(0)}% net-income conversion`;
    }
    if (conv < 70) {
      return `FCF ${fmtB(last.fcf)} vs ${fmtB(last.net_income)} net income (${conv.toFixed(0)}% conversion)`;
    }
  }
  return `FCF ${signedPct(fcfChange)}: ${fmtB(first.fcf)} → ${fmtB(last.fcf)}`;
}

/**
 * CapitalReturnChart caption.
 * Surfaces the dividend-vs-buyback mix in the latest fiscal year.
 */
export function capitalReturnCaption(rows: ConsolidatedFinancialsRow[]): string {
  if (rows.length < 1) return "";
  const last = rows[rows.length - 1];
  const div = last.dividends_paid ?? 0;
  const bb = last.buybacks_paid ?? 0;
  const total = div + bb;
  if (total <= 0) return "";

  const bbPct = (bb / total) * 100;
  if (bbPct >= 75) {
    return `Buyback-heavy in FY${last.fy}: ${fmtB(bb)} buybacks vs ${fmtB(div)} dividends`;
  }
  if (bbPct <= 25) {
    return `Dividend-heavy in FY${last.fy}: ${fmtB(div)} dividends vs ${fmtB(bb)} buybacks`;
  }
  return `Balanced capital return in FY${last.fy}: ${fmtB(div)} dividends + ${fmtB(bb)} buybacks`;
}

/**
 * BalanceSheetTrajectoryChart caption.
 * Net cash / net debt trajectory.
 */
export function balanceSheetCaption(rows: ConsolidatedFinancialsRow[]): string {
  if (rows.length < 2) return "";
  const last = rows[rows.length - 1];
  if (last.cash == null && last.total_debt == null) return "";

  const cash = last.cash ?? 0;
  const debt = last.total_debt ?? 0;
  const netDebt = debt - cash;

  // Show the trend if first row is present
  const first = rows[0];
  if (first.cash != null && first.total_debt != null) {
    const firstNet = first.total_debt - first.cash;
    const delta = netDebt - firstNet;
    if (netDebt < 0 && firstNet < 0) {
      return `Net cash position ${fmtB(-firstNet)} → ${fmtB(-netDebt)} (${delta > 0 ? "shrinking" : "widening"})`;
    }
    if (netDebt > 0 && firstNet > 0) {
      return `Net debt ${fmtB(firstNet)} → ${fmtB(netDebt)} (${signedBps(((delta) / Math.abs(firstNet)) * 100)})`;
    }
    if (firstNet > 0 && netDebt < 0) {
      return `Flipped from ${fmtB(firstNet)} net debt to ${fmtB(-netDebt)} net cash`;
    }
    if (firstNet < 0 && netDebt > 0) {
      return `Flipped from ${fmtB(-firstNet)} net cash to ${fmtB(netDebt)} net debt`;
    }
  }

  if (netDebt < 0) return `Net cash position: ${fmtB(-netDebt)}`;
  return `Net debt: ${fmtB(netDebt)}`;
}

// ─────────────────────────────────────────────────────────────────
// Segment charts (Phase A wiring + Phase C/D)
// ─────────────────────────────────────────────────────────────────

/**
 * SegmentRevenueDonut caption — top-segment dominance.
 */
export function segmentRevenueDonutCaption(latest: CompanySegmentRow[]): string {
  if (!latest || latest.length === 0) return "";
  const total = latest.reduce((s, r) => s + (r.current_revenue || 0), 0);
  if (!total) return "";
  const sorted = [...latest].sort((a, b) => (b.current_revenue || 0) - (a.current_revenue || 0));
  const top = sorted[0];
  const topPct = ((top.current_revenue || 0) / total) * 100;
  if (sorted.length === 1) return `Single reportable segment: ${top.name}`;
  if (topPct >= 70) {
    return `${top.name} dominates: ${topPct.toFixed(0)}% of revenue across ${sorted.length} segments`;
  }
  if (sorted.length >= 3) {
    const second = sorted[1];
    const secondPct = ((second.current_revenue || 0) / total) * 100;
    return `${top.name} ${topPct.toFixed(0)}% / ${second.name} ${secondPct.toFixed(0)}% / ${sorted.length - 2} other`;
  }
  return `${top.name} ${topPct.toFixed(0)}% across ${sorted.length} segments`;
}

/**
 * SegmentMixTrend caption — mix-shift over time.
 */
export function segmentMixTrendCaption(history: SegmentHistory | undefined): string {
  if (!history) return "";
  const periods = Object.keys(history).sort();
  if (periods.length < 2) return "";

  const totalRev = (p: string) => (history[p] || []).reduce((s, r) => s + (r.revenue || 0), 0);
  const sharePct = (p: string, name: string) => {
    const total = totalRev(p);
    if (!total) return null;
    const seg = (history[p] || []).find((r) => r.name === name);
    return ((seg?.revenue || 0) / total) * 100;
  };

  // Compute share delta for each segment between first + last period
  const first = periods[0];
  const last = periods[periods.length - 1];
  const segments = new Set<string>();
  (history[last] || []).forEach((r) => segments.add(r.name));

  let bestGain: { name: string; delta: number } | null = null;
  for (const name of segments) {
    const sFirst = sharePct(first, name);
    const sLast = sharePct(last, name);
    if (sFirst == null || sLast == null) continue;
    const delta = sLast - sFirst;
    if (!bestGain || Math.abs(delta) > Math.abs(bestGain.delta)) {
      bestGain = { name, delta };
    }
  }

  if (!bestGain || Math.abs(bestGain.delta) < 2) {
    return `Mix steady across ${periods.length} periods`;
  }
  return `${bestGain.name} share ${signedBps(bestGain.delta)} over ${periods.length - 1}y`;
}

/**
 * SegmentRevenueTrend caption — fastest-growing segment.
 */
export function segmentRevenueTrendCaption(history: SegmentHistory | undefined): string {
  if (!history) return "";
  const periods = Object.keys(history).sort();
  if (periods.length < 2) return "";
  const first = periods[0];
  const last = periods[periods.length - 1];
  const years = parseInt(last.slice(0, 4)) - parseInt(first.slice(0, 4));
  if (years < 1) return "";

  const segments = new Set<string>();
  (history[last] || []).forEach((r) => segments.add(r.name));

  let best: { name: string; cagr: number } | null = null;
  let worst: { name: string; cagr: number } | null = null;
  for (const name of segments) {
    const fRev = (history[first] || []).find((r) => r.name === name)?.revenue;
    const lRev = (history[last] || []).find((r) => r.name === name)?.revenue;
    const c = cagr(fRev, lRev, years);
    if (c == null) continue;
    if (!best || c > best.cagr) best = { name, cagr: c };
    if (!worst || c < worst.cagr) worst = { name, cagr: c };
  }
  if (!best) return "";
  if (worst && worst.name !== best.name && best.cagr - worst.cagr >= 15) {
    return `${best.name} growing +${best.cagr.toFixed(0)}% CAGR; ${worst.name} ${signedPct(worst.cagr)} — diverging`;
  }
  return `${best.name} fastest at +${best.cagr.toFixed(0)}% CAGR over ${years}y`;
}

/**
 * SegmentOperatingIncomeTrend caption — top profit contributor.
 */
export function segmentOIMarginCaption(history: SegmentHistory | undefined): string {
  if (!history) return "";
  const periods = Object.keys(history).sort();
  if (periods.length < 1) return "";
  const last = periods[periods.length - 1];
  const rows = (history[last] || []).filter((r) => r.operating_income != null);
  if (!rows.length) return "";

  const totalOI = rows.reduce((s, r) => s + (r.operating_income || 0), 0);
  const sortedDesc = [...rows].sort((a, b) => (b.operating_income || 0) - (a.operating_income || 0));
  const top = sortedDesc[0];
  const worstLoser = sortedDesc[sortedDesc.length - 1];

  // Loss-dragger case: at least one segment loses money. Calling the
  // "% of OI" math here is misleading (a profitable segment can
  // exceed 100% of group OI when offset by a loss-maker — e.g. META
  // Family of Apps ($102B) is 123% of group OI ($83B) because Reality
  // Labs (-$19B) drags). Surface the carrier + drag instead.
  if (worstLoser && (worstLoser.operating_income || 0) < 0 && top && (top.operating_income || 0) > 0) {
    return `${top.name} carries the group: ${fmtB(top.operating_income)} OI vs ${worstLoser.name} at ${fmtB(worstLoser.operating_income)}`;
  }

  if (totalOI <= 0) {
    // Group-level loss with no profitable segment standout
    return `${worstLoser.name} OI ${fmtB(worstLoser.operating_income)} drags the group`;
  }

  const topPct = ((top.operating_income || 0) / totalOI) * 100;
  const topMargin = safeMargin(top.operating_income, top.revenue);
  if (topMargin != null) {
    return `${top.name} ${topPct.toFixed(0)}% of OI at ${topMargin.toFixed(0)}% margin`;
  }
  return `${top.name} ${topPct.toFixed(0)}% of operating income`;
}

/**
 * SegmentMarginTrend caption — margin expansion/compression by segment.
 */
export function segmentMarginCaption(history: SegmentHistory | undefined): string {
  if (!history) return "";
  const periods = Object.keys(history).sort();
  if (periods.length < 2) return "";

  // Build per-segment timeline of (period, margin) — only including
  // periods where both revenue AND op income are populated. Segments
  // backfilled later (e.g. META Reality Labs via Phase F) may not
  // appear in the earliest fiscal year, so we anchor to each
  // segment's own first + last populated period rather than the
  // global first + last (which would exclude any segment whose
  // earliest year has NULL op income).
  const allSegments = new Set<string>();
  for (const p of periods) {
    (history[p] || []).forEach((r) => {
      if (r.operating_income != null && r.revenue) allSegments.add(r.name);
    });
  }

  let biggestMove: { name: string; first: number; last: number; delta: number; spanYears: number } | null = null;
  for (const name of allSegments) {
    const margins: Array<[string, number]> = [];
    for (const p of periods) {
      const r = (history[p] || []).find((x) => x.name === name);
      const m = safeMargin(r?.operating_income, r?.revenue);
      if (m != null) margins.push([p, m]);
    }
    if (margins.length < 2) continue;
    const [firstP, firstM] = margins[0];
    const [lastP, lastM] = margins[margins.length - 1];
    const delta = lastM - firstM;
    const spanYears = parseInt(lastP.slice(0, 4)) - parseInt(firstP.slice(0, 4));
    if (!biggestMove || Math.abs(delta) > Math.abs(biggestMove.delta)) {
      biggestMove = { name, first: firstM, last: lastM, delta, spanYears };
    }
  }
  if (!biggestMove) return "";
  if (Math.abs(biggestMove.delta) < 1) {
    // Margins stable; surface a static-margin caption if there's
    // still a single segment with a usable level.
    return `${biggestMove.name} steady at ${biggestMove.last.toFixed(0)}% margin`;
  }
  const yearStr = biggestMove.spanYears > 0 ? ` over ${biggestMove.spanYears}y` : "";
  return `${biggestMove.name} margin ${biggestMove.first.toFixed(0)}% → ${biggestMove.last.toFixed(0)}% (${signedBps(biggestMove.delta)})${yearStr}`;
}

/**
 * SegmentCapexTrend caption — capex concentration.
 */
export function segmentCapexCaption(history: SegmentHistory | undefined): string {
  if (!history) return "";
  const periods = Object.keys(history).sort();
  if (periods.length < 1) return "";
  const last = periods[periods.length - 1];
  const rows = (history[last] || []).filter((r) => r.capex != null && r.capex > 0);
  if (!rows.length) return "";

  const total = rows.reduce((s, r) => s + (r.capex || 0), 0);
  if (!total) return "";
  const sorted = [...rows].sort((a, b) => (b.capex || 0) - (a.capex || 0));
  const top = sorted[0];
  const topPct = ((top.capex || 0) / total) * 100;
  if (topPct >= 70) {
    return `Capex concentrated in ${top.name}: ${topPct.toFixed(0)}% of total (${fmtB(top.capex)})`;
  }
  return `${top.name} leads capex at ${fmtB(top.capex)} (${topPct.toFixed(0)}% of total)`;
}
