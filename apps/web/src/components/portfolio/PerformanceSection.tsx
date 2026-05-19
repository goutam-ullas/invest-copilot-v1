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

type Props = {
  perfData: any;
};

const MONTH_NAMES = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

function fmtPctDelta(v: number): string {
  const p = (v * 100).toFixed(2);
  return v >= 0 ? `+${p}%` : `${p}%`;
}

export function PerformanceSection({ perfData }: Props) {
  const { fmtDS: _fmtDS } = useFormat();
  void _fmtDS; // available for future formatting; unused for now

  if (!perfData?.metrics) return null;

  const m = perfData.metrics;
  const totalReturn = m.total_return;
  const sharpe = m.sharpe_ratio;
  const annualized = m.annualized_return;
  const maxDD = m.max_drawdown;
  const perfBeta = m.beta;
  const spReturnArr = perfData?.benchmarks?.SPY;
  const spReturn = spReturnArr && spReturnArr.length > 0 ? spReturnArr[spReturnArr.length - 1] || 0 : null;
  const spReturnPct = spReturn != null ? (spReturn * 100) : null;
  const totalReturnPct = totalReturn != null ? (totalReturn * 100) : null;

  // Monthly returns heatmap data
  const monthlyReturns: Record<number, Record<number, number>> = {};
  const heatmapYears: number[] = [];
  if (perfData?.dates && perfData?.portfolio_return_series) {
    for (let i = 0; i < perfData.dates.length; i++) {
      const d = new Date(perfData.dates[i]);
      const year = d.getUTCFullYear();
      const month = d.getUTCMonth();
      if (!monthlyReturns[year]) { monthlyReturns[year] = {}; heatmapYears.push(year); }
      // Use last data point of each (year, month) as the cumulative return at that point.
      monthlyReturns[year][month] = perfData.portfolio_return_series[i] || 0;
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

  const metricInterp: Record<string, string> = {
    "Total Return": totalReturnPct != null && spReturnPct != null ? `S&P 500: ${spReturnPct.toFixed(1)}%` : "",
    "Annualized": annualized != null ? (annualized > 0.1 ? "Strong annual pace" : annualized < 0 ? "Losing value over time" : "Modest growth") : "",
    "Sharpe": sharpe != null ? (sharpe < 0 ? "Risk not rewarded" : sharpe < 0.5 ? "Below average" : sharpe < 1 ? "Acceptable" : "Strong risk-adjusted") : "",
    "Sortino": (() => { const s = m.sortino_ratio; if (s == null) return ""; return s > 1.5 ? "Excellent downside-adjusted returns" : s > 1 ? "Good risk-reward on the downside" : s > 0 ? "Moderate — returns barely compensate downside risk" : "Negative — downside losses dominate returns"; })(),
    "Beta": perfBeta != null ? (perfBeta > 1.2 ? "Amplifies market moves" : perfBeta < 0.8 ? "Defensive" : "Tracks the market") : "",
    "Alpha": (() => { const a = m.alpha; if (a == null) return ""; return a > 0 ? "Excess return over benchmark" : "Underperforming benchmark"; })(),
    "Max Drawdown": maxDD != null ? "Worst peak-to-trough" : "",
    "Volatility": (() => { const v = m.volatility; if (v == null) return ""; return v > 0.25 ? "High — large daily swings" : v > 0.15 ? "Elevated fluctuations" : "Low — steady returns"; })(),
  };

  return (
    <div style={{ marginTop: 20 }}>
      {totalReturn != null && (
        <p className="rptNarrative" style={{ marginBottom: 12 }}>
          Your portfolio {totalReturn >= 0 ? "returned" : "declined"} <strong>{Math.abs(totalReturn * 100).toFixed(1)}%</strong>
          {spReturnPct != null ? <>{totalReturnPct != null && totalReturnPct > spReturnPct ? ", outperforming" : ", underperforming"} the S&P 500's {spReturnPct.toFixed(1)}%</> : ""}.
          {sharpe != null && sharpe < 0 ? " The negative Sharpe ratio means you're not being compensated for the risk you're taking — consider whether your holdings match your risk tolerance." :
          sharpe != null && sharpe > 1 ? " A Sharpe above 1.0 means strong risk-adjusted returns — good compensation for volatility." : ""}
          {maxDD != null && maxDD < -0.15 ? ` Your worst drawdown of ${(maxDD * 100).toFixed(1)}% shows meaningful downside exposure.` : ""}
        </p>
      )}
      <div className="anPerfMetrics">
        {([
          ["Total Return", m.total_return, "pct"],
          ["Annualized", m.annualized_return, "pct"],
          ["Sharpe", m.sharpe_ratio, "negative_bad"],
          ["Sortino", m.sortino_ratio, "negative_bad"],
          ["Beta", m.beta, "neutral"],
          ["Alpha", m.alpha, "pct"],
          ["Max Drawdown", m.max_drawdown, "pct"],
          ["Volatility", m.volatility, "pct_abs"],
        ] as [string, number | null, string][]).map(([label, val, colorType]) => {
          let colorClass = "";
          if (val != null) {
            if (colorType === "pct") colorClass = val >= 0 ? "anGreen" : "anRed";
            else if (colorType === "negative_bad") colorClass = val < 0 ? "anRed" : "";
          }
          const isPct = colorType === "pct";
          const isPctAbs = colorType === "pct_abs";
          return (
            <div key={label} className="anPerfMetric">
              <div className="anPerfMetricLabel">{label}</div>
              <div className={`anPerfMetricValue ${colorClass}`}>
                {val != null ? (isPct ? fmtPctDelta(val) : isPctAbs ? `${(val * 100).toFixed(1)}%` : val.toFixed(2)) : "—"}
              </div>
              {metricInterp[label] && <div className="anPerfMetricInterp">{metricInterp[label]}</div>}
            </div>
          );
        })}
      </div>
      {heatmapYears.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div className="rptChartLabel">Monthly returns</div>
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
