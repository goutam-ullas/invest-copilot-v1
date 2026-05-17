"use client";

/**
 * FinancialsTrajectoryChart — grouped vertical bars showing revenue,
 * operating income, and net income side-by-side per fiscal year.
 *
 * Phase A (2026-05-16) — consolidated trajectory layer. Surfaces the
 * 5–8yr trend that was always in `company_facts_canonical` (XBRL) but
 * never exposed to the UI. Helps an investor see whether the company
 * is compounding (top + bottom line both growing) vs. squeezing
 * margins (rev up, OI/NI flat) vs. one-time tailwinds.
 *
 * Data: `financialsHistory.annual` — backend
 * `/engines/analyst/financials-history?symbol=X`. Nulls allowed per
 * metric per year; recharts skips them gracefully.
 */

import React, { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  ConsolidatedFinancialsHistory,
  ConsolidatedFinancialsRow,
} from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { getAxisStyle, getChartColors } from "@/components/charts/theme";
import { revenueOpNiCaption } from "./captionHelpers";

export type FinancialsTrajectoryChartProps = {
  data?: ConsolidatedFinancialsHistory | null;
};

const SERIES: Array<{ key: keyof ConsolidatedFinancialsRow; label: string; color: string }> = [
  { key: "revenue", label: "Revenue", color: "#1A8FD4" },
  { key: "operating_income", label: "Operating income", color: "#4ade80" },
  { key: "net_income", label: "Net income", color: "#a78bfa" },
];

function fmtUsdShort(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v) || v === 0) return v === 0 ? "$0" : "—";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(0)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(0)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

function fmtYoyPct(curr: number | null | undefined, prev: number | null | undefined): string | null {
  if (curr == null || prev == null || !Number.isFinite(curr) || !Number.isFinite(prev) || prev === 0) {
    return null;
  }
  const pct = ((curr - prev) / Math.abs(prev)) * 100;
  if (!Number.isFinite(pct)) return null;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(0)}%`;
}

export function FinancialsTrajectoryChart({ data }: FinancialsTrajectoryChartProps) {
  const isMobile = useIsMobile();
  const annual = data?.annual || [];

  const rows = useMemo(() => {
    return annual.map((r) => ({
      fyLabel: `FY${r.fy}`,
      fy: r.fy,
      revenue: r.revenue,
      operating_income: r.operating_income,
      net_income: r.net_income,
    }));
  }, [annual]);

  if (rows.length < 2) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Revenue · operating income · net income" />
        <EmptyState label="Not enough fiscal-year history to show a trajectory." />
      </div>
    );
  }

  const cc = getChartColors();
  const ax = getAxisStyle();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Revenue · operating income · net income"
        hint={`${rows.length} fiscal years`}
        caption={revenueOpNiCaption(annual)}
      />
      <div
        style={{
          padding: isMobile ? "12px" : "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 12,
        }}
      >
        <div style={{ width: "100%", height: isMobile ? 220 : 300 }}>
          <ResponsiveContainer>
            <BarChart
              data={rows}
              // top margin bumped from 8 → 28 to host the value + YoY%
              // labels above the latest-year bar group.
              margin={{ top: 28, right: 12, bottom: 4, left: 0 }}
              // 2026-05-17 — barGap controls spacing BETWEEN bars in the
              // same group (revenue/OI/NI for one FY). Default 4px made
              // the 3 bars feel disconnected; 1px clusters them so each
              // year reads as one "group" while still being individually
              // distinguishable.
              barGap={1}
              barCategoryGap="22%"
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="fyLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={56}
              />
              <Tooltip
                // 2026-05-17 — disable the Recharts cursor highlight rect.
                // It rendered as a dark band over the hovered bar group
                // (4% white on a near-black background actually reads as
                // a slightly lighter strip — but on the bars themselves
                // it looked like a darkening overlay). The tooltip card
                // is enough affordance.
                cursor={false}
                content={<GroupedTooltip />}
                wrapperStyle={{ zIndex: 1000, outline: "none" }}
              />
              {SERIES.map((s) => (
                <Bar key={s.key as string} dataKey={s.key as string} fill={s.color} maxBarSize={36}>
                  {/* 2026-05-17 — value + YoY% chip on the latest year
                      ONLY. All other bars render no label so the chart
                      stays clean. Renderer reads the row index and
                      compares to lastIndex computed in scope. */}
                  <LabelList
                    dataKey={s.key as string}
                    content={(props: any) => (
                      <LatestBarLabel
                        {...props}
                        rows={rows}
                        seriesKey={s.key as string}
                        color={s.color}
                      />
                    )}
                  />
                </Bar>
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 12,
            paddingTop: 8,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.08))",
          }}
        >
          {SERIES.map((s) => (
            <span
              key={s.key as string}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem", color: "var(--text)" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: s.color }} />
              <span style={{ fontWeight: 500 }}>{s.label}</span>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * LatestBarLabel — renders a small "$value · +YoY%" chip above the
 * rightmost bar in a series; returns null for all other bars so the
 * chart stays clean. Reads the data row from the rows array passed
 * down (Recharts' default props don't carry the previous row, so we
 * thread the full list in).
 */
function LatestBarLabel({
  x,
  y,
  width,
  index,
  rows,
  seriesKey,
  color,
}: any) {
  const lastIdx = rows.length - 1;
  if (index !== lastIdx) return null;
  const curr = rows[index]?.[seriesKey];
  const prev = rows[index - 1]?.[seriesKey];
  if (curr == null || !Number.isFinite(curr)) return null;
  const valueStr = fmtUsdShort(curr);
  const yoy = fmtYoyPct(curr, prev);
  // Centered above the bar with a 4px gap. Recharts gives top-left x/y
  // plus width of the bar — center = x + width/2.
  const cx = (x ?? 0) + (width ?? 0) / 2;
  const cy = (y ?? 0) - 6;
  // Color the YoY % by direction (green up / red down).
  const yoyColor =
    yoy && yoy.startsWith("-") ? "#f87171" : "#4ade80";
  return (
    <g style={{ pointerEvents: "none" }}>
      <text
        x={cx}
        y={cy}
        textAnchor="middle"
        fontSize={10}
        fontWeight={700}
        fill={color}
        fontFamily="var(--mono, ui-monospace, monospace)"
        style={{ paintOrder: "stroke", stroke: "#0a0b0d", strokeWidth: 3, strokeLinejoin: "round" }}
      >
        {valueStr}
      </text>
      {yoy && (
        <text
          x={cx}
          y={cy - 11}
          textAnchor="middle"
          fontSize={8.5}
          fontWeight={600}
          fill={yoyColor}
          fontFamily="var(--mono, ui-monospace, monospace)"
          style={{ paintOrder: "stroke", stroke: "#0a0b0d", strokeWidth: 3, strokeLinejoin: "round" }}
        >
          {yoy}
        </text>
      )}
    </g>
  );
}

function GroupedTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div
      style={{
        padding: "10px 12px",
        // Literal hex so the card is reliably opaque (matches the price
        // chart tooltip treatment).
        background: "#0e1014",
        border: "1px solid rgba(255,255,255,0.22)",
        borderRadius: 6,
        boxShadow: "0 12px 32px rgba(0,0,0,0.7)",
        fontSize: "0.78rem",
        color: "#e8eaed",
        minWidth: 220,
        zIndex: 10,
      }}
    >
      <div style={{ fontWeight: 600, marginBottom: 6 }}>{label}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {payload.map((p: any) => {
          const series = SERIES.find((s) => s.key === p.dataKey);
          return (
            <div
              key={p.dataKey}
              style={{ display: "grid", gridTemplateColumns: "10px 1fr auto", gap: 8, alignItems: "center" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: p.color }} />
              <span>{series?.label || p.dataKey}</span>
              <span style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>
                {fmtUsdShort(p.value)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
