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
import { fmtCurrencyCompact } from "@/lib/format";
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
  /** Current market value, used only when the performance response has no NAV series yet. */
  totalValue?: number | null;
  /**
   * CTA plan 2b — sends a PORTFOLIO-level prompt to the chat rail. Present so
   * the Performance section is no longer a read-only dead-end; mirrors the
   * Ask/Challenge footer the Exposure/Risk sections get in AnalysisTerminal.
   * Performance lives here (not in AnalysisTerminal's embedded render), so its
   * footer is wired through this prop from PortfolioScreen's askDawo.
   */
  onAskDawo?: (prompt: string) => void;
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

function fmtPp(deltaPct: number): string {
  const v = Math.abs(deltaPct);
  return v < 0.1 ? "0.1" : v.toFixed(1);
}

const MONTH_NAMES = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

function fmtPctDelta(v: number): string {
  const p = (v * 100).toFixed(2);
  return v >= 0 ? `+${p}%` : `${p}%`;
}

export function PerformanceSection({ perfData, divYield, totalValue, onAskDawo }: Props) {
  const { fmtDS: _fmtDS } = useFormat();
  void _fmtDS; // available for future formatting; unused for now

  if (!perfData?.metrics) return null;

  const m = perfData.metrics;
  const navSeries = Array.isArray(perfData.portfolio_nav)
    ? perfData.portfolio_nav.filter((value: unknown): value is number => typeof value === "number" && Number.isFinite(value))
    : [];
  const startValue = navSeries[0] ?? null;
  const endValue = navSeries[navSeries.length - 1] ?? totalValue ?? null;
  const periodDollarChange = startValue != null && endValue != null
    ? endValue - startValue
    : endValue != null && typeof m.total_return === "number"
      ? endValue * m.total_return
      : null;
  let peakValue = navSeries[0] ?? null;
  let largestFallDollars: number | null = null;
  for (const value of navSeries) {
    peakValue = peakValue == null ? value : Math.max(peakValue, value);
    const fall = peakValue - value;
    largestFallDollars = largestFallDollars == null ? fall : Math.max(largestFallDollars, fall);
  }
  if ((largestFallDollars == null || largestFallDollars === 0) && endValue != null && typeof m.max_drawdown === "number") {
    largestFallDollars = Math.abs(m.max_drawdown) * endValue;
  }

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

  // SPY benchmark last value — used to interp Return as "outperforming
  // / lagging benchmark by Xpp" when present.
  const spyArr = perfData?.benchmarks?.SPY;
  const spReturn = Array.isArray(spyArr) && spyArr.length > 0 ? spyArr[spyArr.length - 1] : null;

  // 2026-05-19 (round 3) — slightly more explanatory interp text per
  // tile. Crisp 4-7 word phrases that say what the user's number
  // means without becoming a sentence.
  function interpFor(label: string, val: number | null | undefined): string {
    if (val == null || !Number.isFinite(val)) return "";
    switch (label) {
      case "Return": {
        if (spReturn == null) {
          return val >= 0 ? "Positive period return" : "Negative period return";
        }
        const deltaPct = (val - spReturn) * 100;
        if (Math.abs(deltaPct) < 0.5) return "Roughly tracking the benchmark";
        return deltaPct > 0
          ? `Outperforming benchmark by ${fmtPp(deltaPct)}pp`
          : `Trailing benchmark by ${fmtPp(deltaPct)}pp`;
      }
      case "Sharpe":
        return val < 0 ? "Risk isn't paying off"
          : val < 0.5 ? "Modest reward for the risk"
          : val < 1 ? "Decent return per unit of risk"
          : "Strong return per unit of risk";
      case "Sortino":
        return val < 0 ? "Downside losses dominate returns"
          : val < 1 ? "Modestly compensating downside risk"
          : val < 1.5 ? "Solid downside-adjusted return"
          : "Excellent downside-adjusted return";
      case "Beta":
        return val > 1.2 ? "Bigger swings than the market"
          : val < 0.8 ? "Steadier than the market"
          : "Moves with the market";
      case "Alpha":
        return val > 0 ? "Beating the benchmark" : "Lagging the benchmark";
      case "Max Drawdown":
        return val < -0.25 ? "Severe peak-to-trough drop"
          : val < -0.10 ? "Notable downside exposure"
          : "Mild — limited downside";
      case "Volatility":
        return val > 0.25 ? "Sharp daily swings"
          : val > 0.15 ? "Moderate day-to-day movement"
          : "Steady — small daily moves";
      case "Div Yield":
        return val < 1.5 ? "Growth-tilted — little income"
          : val < 3 ? "Modest dividend income"
          : "Income-focused holdings";
      default:
        return "";
    }
  }

  return (
    <div style={{ marginTop: 20 }}>
      <div className="portfolioPerformanceImpact" aria-label="Portfolio performance impact in dollars">
        <div>
          <span>Portfolio value</span>
          <strong className="rd-num">{endValue != null ? fmtCurrencyCompact(endValue) : "—"}</strong>
          <p>Latest value in this performance window</p>
        </div>
        <div>
          <span>Period change</span>
          <strong className="rd-num">{periodDollarChange != null ? fmtCurrencyCompact(periodDollarChange) : "—"}</strong>
          <p>{typeof m.total_return === "number" ? fmtPctDelta(m.total_return) : "Return is still being calculated"}</p>
        </div>
        <div>
          <span>Largest fall</span>
          <strong className="rd-num">{largestFallDollars != null ? fmtCurrencyCompact(largestFallDollars) : "—"}</strong>
          <p>{typeof m.max_drawdown === "number" ? `${(Math.abs(m.max_drawdown) * 100).toFixed(1)}% peak to trough` : "Waiting for enough history"}</p>
        </div>
      </div>
      <details className="portfolioMeasurementDetails portfolioPerformanceDetails">
        <summary>
          <span>Performance detail</span>
          <b>Ratios, risk, and income</b>
        </summary>
        <div className="anPerfMetrics portfolioPerformanceMetricGrid">
        {([
          // 2026-05-19 (round 3) — Return moved here from the chart
          // header chip. Lands as the first tile so the 8-tile grid
          // sits 4-per-row on desktop.
          ["Return", m.total_return, "pct"],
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
          const interp = interpFor(label, val);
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
              {interp && <div className="anPerfMetricInterp">{interp}</div>}
            </div>
          );
        })}
        </div>
      </details>
      {heatmapYears.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div className="rptChartLabel rptChartLabel--title" style={{ marginBottom: 8 }}>Monthly returns</div>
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
      {/* CTA plan 2b — section-level Ask/Challenge so Performance isn't a
          read-only dead-end. Both send a PORTFOLIO-level prompt to chat,
          mirroring the Exposure/Risk footers. Research, not advice. */}
      {onAskDawo && (
        <div className="inlineToolRow" style={{ marginTop: 12, marginBottom: 4 }}>
          <button
            type="button"
            className="inlineToolBtn"
            onClick={() => onAskDawo("Break down my portfolio's performance — return vs the S&P 500, Sharpe, and drawdowns. Is this good or just a rising market?")}
          >
            <span className="inlineToolLabel">Ask Dawo about this</span>
            <span className="inlineToolDesc">Talk through what this means for your portfolio</span>
          </button>
          <button
            type="button"
            className="inlineToolBtn"
            onClick={() => onAskDawo("Challenge my performance read — argue that my returns are luck or hidden risk, not skill, and what the numbers would have to show to prove it.")}
          >
            <span className="inlineToolLabel">Challenge this read</span>
            <span className="inlineToolDesc">Make Dawo argue the other side and stress-test it</span>
          </button>
        </div>
      )}
    </div>
  );
}
