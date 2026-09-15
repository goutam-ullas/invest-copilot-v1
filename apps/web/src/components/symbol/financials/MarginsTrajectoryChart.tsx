"use client";

/**
 * MarginsTrajectoryChart — three-line chart showing gross, operating,
 * and net margin trends. Phase A (2026-05-16).
 *
 * Derives each margin from `financialsHistory.annual`:
 *   gross_margin     = gross_profit / revenue
 *   operating_margin = operating_income / revenue
 *   net_margin       = net_income / revenue
 *
 * Expanding margins = pricing power or scale leverage. Compressing
 * margins = competitive pressure or cost inflation. Spread between
 * the three reveals where the leakage is (e.g. gross stays flat but
 * operating compresses → SG&A or R&D growing faster than revenue).
 *
 * Lines (not bars) because margins are intensive metrics — they don't
 * sum, they trend.
 */

import React, { useMemo } from "react";
import {
  CartesianGrid,
  LabelList,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ConsolidatedFinancialsHistory } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { getAxisStyle, getChartColors, getYAxisWidth } from "@/components/charts/theme";
import { marginsCaption } from "./captionHelpers";

export type MarginsTrajectoryChartProps = {
  data?: ConsolidatedFinancialsHistory | null;
};

const SERIES = [
  { key: "gross_margin" as const, label: "Gross margin", color: "#1A8FD4" },
  { key: "operating_margin" as const, label: "Operating margin", color: "#4ade80" },
  { key: "net_margin" as const, label: "Net margin", color: "#a78bfa" },
];

function safeDiv(a: number | null, b: number | null): number | null {
  if (a == null || b == null || !Number.isFinite(a) || !Number.isFinite(b) || b === 0) return null;
  const v = a / b;
  return v > 1 || v < -1 ? null : v;
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(1)}%`;
}

export function MarginsTrajectoryChart({ data }: MarginsTrajectoryChartProps) {
  const isMobile = useIsMobile();
  const annual = data?.annual || [];

  const rows = useMemo(() => {
    return annual.map((r) => ({
      fyLabel: `FY${r.fy}`,
      gross_margin: safeDiv(r.gross_profit, r.revenue),
      operating_margin: safeDiv(r.operating_income, r.revenue),
      net_margin: safeDiv(r.net_income, r.revenue),
    }));
  }, [annual]);

  // Need at least 2 periods AND at least one margin series with ≥2 values
  const hasAnySeries = SERIES.some(
    (s) => rows.filter((r) => r[s.key] != null).length >= 2,
  );
  if (rows.length < 2 || !hasAnySeries) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Margins over time" />
        <EmptyState label="Not enough margin history to show a trajectory." />
      </div>
    );
  }

  const cc = getChartColors();
  const ax = getAxisStyle();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Margins over time"
        hint={`${rows.length} fiscal years`}
        caption={marginsCaption(annual)}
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
        <div style={{ width: "100%", height: isMobile ? 180 : 260 }}>
          <ResponsiveContainer>
            <LineChart
              data={rows}
              margin={{
                top: isMobile ? 18 : 22,
                right: isMobile ? 36 : 56,
                bottom: 4,
                left: 0,
              }}
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="fyLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={getYAxisWidth("percent", isMobile)}
              />
              <Tooltip cursor={{ stroke: cc.cursor }} content={<MarginTooltip />} />
              {SERIES.map((s) => (
                <Line
                  key={s.key}
                  dataKey={s.key}
                  stroke={s.color}
                  strokeWidth={2}
                  dot={{ fill: s.color, r: 3 }}
                  connectNulls
                  isAnimationActive={false}
                >
                  {/* Endpoint label only — value in line tone, no YoY%
                      since the legend below already carries the latest
                      number plus margins read trend-first. */}
                  <LabelList
                    dataKey={s.key}
                    content={(props: any) => (
                      <LatestPointLabel
                        {...props}
                        rows={rows}
                        seriesKey={s.key}
                        color={s.color}
                      />
                    )}
                  />
                </Line>
              ))}
            </LineChart>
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
          {SERIES.map((s) => {
            const latest = rows[rows.length - 1]?.[s.key];
            return (
              <span
                key={s.key}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem", color: "var(--text)" }}
              >
                <span style={{ width: 10, height: 10, borderRadius: 2, background: s.color }} />
                <span style={{ fontWeight: 500 }}>{s.label}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtPct(latest)}
                </span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** Endpoint label for the latest year on each margin line. */
function LatestPointLabel({ x, y, index, rows, seriesKey, color }: any) {
  const lastIdx = rows.length - 1;
  if (index !== lastIdx) return null;
  const v = rows[index]?.[seriesKey];
  if (v == null || !Number.isFinite(v)) return null;
  return (
    <g style={{ pointerEvents: "none" }}>
      <text
        x={(x ?? 0) + 6}
        y={(y ?? 0) + 4}
        fontSize={10}
        fontWeight={700}
        fill={color}
        fontFamily="var(--mono, ui-monospace, monospace)"
        style={{ paintOrder: "stroke", stroke: getChartColors().labelStroke, strokeWidth: 3, strokeLinejoin: "round" }}
      >
        {`${(v * 100).toFixed(1)}%`}
      </text>
    </g>
  );
}

function MarginTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div
      style={{
        padding: "10px 12px",
        background: "#0e1014",
        border: "1px solid var(--border)",
        borderRadius: 6,
        boxShadow: "0 12px 32px rgba(0,0,0,0.7)",
        fontSize: "0.78rem",
        color: "#e8eaed",
        minWidth: 220,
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
              <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>
                {fmtPct(p.value)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
