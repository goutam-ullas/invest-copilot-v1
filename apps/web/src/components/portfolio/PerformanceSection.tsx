"use client";

/**
 * PerformanceSection — perf metrics tiles + monthly heatmap.
 *
 * 2026-05-19 — Lifted out of AnalysisTerminal.renderPerformanceSection
 * so it can render inline under PortfolioScreen's Overview, right
 * below PerformanceChart. The dedicated "Performance" jump-bar entry
 * was retired in the same change — the merged Overview now answers
 * both "what's the chart" and "what are the numbers" in one section.
 *
 * Presentational. Takes the same `perfData` shape returned by
 * `portfolioPerformance("year")` — PortfolioScreen owns the fetch and
 * passes it in.
 */

import React from "react";
import { useFormat } from "@/lib/useFormat";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type Props = {
  perfData: any;
  /**
   * Portfolio-level weighted dividend yield from `xray.income.div_yield`
   * (already on percentage scale — 1.35 = 1.35%). Surfaces as a tile
   * alongside the perf metrics; was on Analysis Snapshot's Key Metrics
   * row pre-merge and lost in the consolidation.
   */
  divYield?: number | null;
};

// Glossary keys for the `?` hover tooltips on each metric tile.
const TERM_FOR: Record<string, GlossaryTerm> = {
  "Sharpe": "sharpe",
  "Sortino": "sortino",
  "Beta": "beta",
  "Alpha": "alpha",
  "Max Drawdown": "max_drawdown_perf",
  "Volatility": "volatility",
  "Div Yield": "div_yield",
};

const MONTH_NAMES = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

function fmtPctDelta(v: number): string {
  const p = (v * 100).toFixed(2);
  return v >= 0 ? `+${p}%` : `${p}%`;
}

export function PerformanceSection({ perfData, divYield }: Props) {
  const { fmtDS: _fmtDS } = useFormat();
  void _fmtDS; // available for future formatting; unused for now

  if (!perfData?.metrics) return null;

  const m = perfData.metrics;

  // Track which years carry data so the heatmap can render per-year rows.
  const heatmapYears: number[] = [];
  if (perfData?.dates && perfData?.portfolio_return_series) {
    const seen = new Set<number>();
    for (let i = 0; i < perfData.dates.length; i++) {
      const d = new Date(perfData.dates[i]);
      const year = d.getUTCFullYear();
      if (!seen.has(year)) { seen.add(year); heatmapYears.push(year); }
    }
  }
  // Derive month-over-month deltas so the heatmap shows per-month returns rather than cumulative.
  const monthlyDeltas: Record<number, Record<number, number>> = {};
  let prev: number | null = null;
  if (perfData?.dates) {
    // Walk through dates in order; for each completed month boundary, record (current - prev) * 100.
    const byYM: Record<string, { year: number; month: number; cum: number }> = {};
    for (let i = 0; i < perfData.dates.length; i++) {
      const d = new Date(perfData.dates[i]);
      const key = `${d.getUTCFullYear()}-${d.getUTCMonth()}`;
      byYM[key] = { year: d.getUTCFullYear(), month: d.getUTCMonth(), cum: perfData.portfolio_return_series[i] || 0 };
    }
    const orderedKeys = Object.keys(byYM).sort();
    for (const k of orderedKeys) {
      const { year, month, cum } = byYM[k];
      const delta = prev == null ? cum : cum - prev;
      if (!monthlyDeltas[year]) monthlyDeltas[year] = {};
      monthlyDeltas[year][month] = delta * 100;
      prev = cum;
    }
  }

  // Per-metric interpretive copy was retired 2026-05-19: the narrative
  // paragraph above the tiles + the inline interp blurbs duplicated
  // what the chart already shows, and every tile now has a `?` Jargon
  // tooltip that explains the metric on hover. The interp text is
  // gone; the Jargon explainer is the single source of "what is this".

  return (
    <div style={{ marginTop: 20 }}>
      <div className="anPerfMetrics">
        {([
          // Total Return + Annualized dropped 2026-05-19 — redundant
          // with the percentage axis on the chart immediately above.
          ["Sharpe", m.sharpe_ratio, "negative_bad"],
          ["Sortino", m.sortino_ratio, "negative_bad"],
          ["Beta", m.beta, "neutral"],
          ["Alpha", m.alpha, "pct"],
          ["Max Drawdown", m.max_drawdown, "pct"],
          ["Volatility", m.volatility, "pct_abs"],
          // Div Yield restored after Snapshot retirement. Backend
          // already on percentage scale (1.35 = 1.35%), so we use the
          // pct_unscaled formatter — value rendered as `${v.toFixed(2)}%`.
          ["Div Yield", divYield ?? null, "pct_unscaled"],
        ] as [string, number | null, string][]).map(([label, val, colorType]) => {
          let colorClass = "";
          if (val != null) {
            if (colorType === "pct") colorClass = val >= 0 ? "anGreen" : "anRed";
            else if (colorType === "negative_bad") colorClass = val < 0 ? "anRed" : "";
          }
          const isPct = colorType === "pct";
          const isPctAbs = colorType === "pct_abs";
          const isPctUnscaled = colorType === "pct_unscaled";
          const term = TERM_FOR[label];
          return (
            <div key={label} className="anPerfMetric">
              <div className="anPerfMetricLabel" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                <span>{label}</span>
                {term && <Jargon term={term} iconOnly />}
              </div>
              <div className={`anPerfMetricValue ${colorClass}`}>
                {val != null
                  ? (isPct
                      ? fmtPctDelta(val)
                      : isPctAbs
                        ? `${(val * 100).toFixed(1)}%`
                        : isPctUnscaled
                          ? `${val.toFixed(2)}%`
                          : val.toFixed(2))
                  : "—"}
              </div>
            </div>
          );
        })}
      </div>
      {heatmapYears.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--text)", marginBottom: 8 }}>Monthly returns</div>
          <div className="anHeatmap">
            <div className="anHeatRow anHeatHeader">
              <div className="anHeatCell anHeatYearCell" />
              {MONTH_NAMES.map((mn, i) => <div key={`${mn}-${i}`} className="anHeatCell anHeatMonthLabel">{mn}</div>)}
            </div>
            {heatmapYears.map((year) => (
              <div key={year} className="anHeatRow">
                <div className="anHeatCell anHeatYearCell">{year}</div>
                {Array.from({ length: 12 }, (_, mm) => {
                  const val = monthlyDeltas[year]?.[mm];
                  if (val == null) return <div key={mm} className="anHeatCell anHeatEmpty">—</div>;
                  const intensity = Math.min(Math.abs(val) / 10, 1);
                  const bg = val >= 0 ? `rgba(34,197,94,${0.15 + intensity * 0.6})` : `rgba(239,68,68,${0.15 + intensity * 0.6})`;
                  return <div key={mm} className="anHeatCell" style={{ background: bg }} title={`${MONTH_NAMES[mm]} ${year}: ${val.toFixed(1)}%`}>{val.toFixed(1)}</div>;
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
