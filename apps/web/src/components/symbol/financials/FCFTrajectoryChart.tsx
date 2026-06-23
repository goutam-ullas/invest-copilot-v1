"use client";

/**
 * FCFTrajectoryChart — Phase B (2026-05-16). Single-series vertical
 * bars showing free cash flow per fiscal year, with the conversion
 * ratio (FCF / net income) as a small label so investors can see
 * earnings-quality trajectory at the same time as cash generation.
 *
 * FCF = Op cash flow − Capex. Both pulled from `company_facts_canonical`
 * (XBRL). Bars are tone-coded: green when FCF is growing year-over-year,
 * red when it's contracting (capital-intensity spike or operating
 * pressure). The accompanying op-cash-flow line on top of the bars
 * shows the gap between what the business generates and what it
 * reinvests in PP&E.
 */

import React, { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Line,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ConsolidatedFinancialsHistory } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { getAxisStyle, getChartColors, getYAxisWidth } from "@/components/charts/theme";
import { fcfCaption } from "./captionHelpers";

export type FCFTrajectoryChartProps = {
  data?: ConsolidatedFinancialsHistory | null;
};

function fmtUsdShort(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (v === 0) return "$0";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(0)}M`;
  return `${sign}$${abs.toFixed(0)}`;
}

export function FCFTrajectoryChart({ data }: FCFTrajectoryChartProps) {
  const isMobile = useIsMobile();
  const annual = data?.annual || [];

  const rows = useMemo(() => {
    return annual.map((r) => ({
      fyLabel: `FY${r.fy}`,
      fcf: r.fcf ?? null,
      op_cash_flow: r.op_cash_flow ?? null,
      capex: r.capex ?? null,
      conversion: r.fcf != null && r.net_income && r.net_income > 0 ? r.fcf / r.net_income : null,
    }));
  }, [annual]);

  const hasFcf = rows.filter((r) => r.fcf != null).length >= 2;
  if (!hasFcf) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Free cash flow over time" />
        <EmptyState label="Not enough FCF history to show a trajectory." />
      </div>
    );
  }

  const cc = getChartColors();
  const ax = getAxisStyle();
  const latest = rows[rows.length - 1];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Free cash flow over time"
        hint={`${rows.length} fiscal years`}
        caption={fcfCaption(annual)}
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
            <ComposedChart
              data={rows}
              margin={{
                top: isMobile ? 20 : 28,
                right: isMobile ? 36 : 56,
                bottom: 4,
                left: 0,
              }}
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="fyLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={getYAxisWidth("money", isMobile)}
              />
              <ReferenceLine y={0} stroke={cc.referenceLine} strokeDasharray="2 2" />
              <Tooltip cursor={false} content={<FCFTooltip />} wrapperStyle={{ zIndex: 1000, outline: "none" }} />
              <Bar dataKey="fcf" maxBarSize={48}>
                {rows.map((r, i) => {
                  const prev = i > 0 ? rows[i - 1].fcf : null;
                  const growing = prev != null && r.fcf != null && r.fcf >= prev;
                  const color =
                    r.fcf != null && r.fcf < 0
                      ? "#f87171"
                      : growing
                      ? "#4ade80"
                      : "#1A8FD4";
                  return <Cell key={i} fill={color} />;
                })}
                <LabelList
                  dataKey="fcf"
                  content={(props: any) => (
                    <LatestBarLabel
                      {...props}
                      rows={rows}
                      seriesKey="fcf"
                      color="#1A8FD4"
                    />
                  )}
                />
              </Bar>
              <Line
                type="monotone"
                dataKey="op_cash_flow"
                stroke="#fbbf24"
                strokeWidth={2}
                dot={{ fill: "#fbbf24", r: 3 }}
                connectNulls
                isAnimationActive={false}
              >
                <LabelList
                  dataKey="op_cash_flow"
                  content={(props: any) => (
                    <LatestPointLabel
                      {...props}
                      rows={rows}
                      seriesKey="op_cash_flow"
                      color="#fbbf24"
                    />
                  )}
                />
              </Line>
            </ComposedChart>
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
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem" }}>
            <span style={{ width: 10, height: 10, borderRadius: 2, background: "#4ade80" }} />
            <span style={{ fontWeight: 500, color: "var(--text)" }}>FCF (bars)</span>
            <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              {fmtUsdShort(latest.fcf)}
            </span>
          </span>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem" }}>
            <span style={{ width: 10, height: 10, borderRadius: 2, background: "#fbbf24" }} />
            <span style={{ fontWeight: 500, color: "var(--text)" }}>Operating cash flow (line)</span>
            <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              {fmtUsdShort(latest.op_cash_flow)}
            </span>
          </span>
          {latest.conversion != null && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem" }}>
              <span style={{ fontWeight: 500, color: "var(--muted)" }}>FCF / Net income</span>
              <span className="rd-num" style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>
                {(latest.conversion * 100).toFixed(0)}%
              </span>
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function FCFTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  const fcfEntry = payload.find((p: any) => p.dataKey === "fcf");
  const ocfEntry = payload.find((p: any) => p.dataKey === "op_cash_flow");
  const row = payload[0]?.payload;
  return (
    <div
      style={{
        padding: "10px 12px",
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border)",
        borderRadius: 6,
        boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
        fontSize: "0.78rem",
        color: "var(--text)",
        minWidth: 220,
      }}
    >
      <div style={{ fontWeight: 600, marginBottom: 6 }}>{label}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {ocfEntry && (
          <Row label="Operating CF" value={ocfEntry.value} color="#fbbf24" />
        )}
        {row?.capex != null && <Row label="Capex" value={-row.capex} color="#f87171" />}
        {fcfEntry && (
          <Row label="Free cash flow" value={fcfEntry.value} color="#4ade80" bold />
        )}
      </div>
    </div>
  );
}

function Row({ label, value, color, bold }: { label: string; value: number; color: string; bold?: boolean }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "10px 1fr auto", gap: 8, alignItems: "center" }}>
      <span style={{ width: 10, height: 10, borderRadius: 2, background: color }} />
      <span>{label}</span>
      <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", fontWeight: bold ? 700 : 600 }}>
        {fmtUsdShort(value)}
      </span>
    </div>
  );
}

function fmtYoyPct(curr: number | null | undefined, prev: number | null | undefined): string | null {
  if (curr == null || prev == null || !Number.isFinite(curr) || !Number.isFinite(prev) || prev === 0) return null;
  const pct = ((curr - prev) / Math.abs(prev)) * 100;
  if (!Number.isFinite(pct)) return null;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(0)}%`;
}

/** "$value · +YoY%" chip above the latest bar. */
function LatestBarLabel({ x, y, width, index, rows, seriesKey, color }: any) {
  const lastIdx = rows.length - 1;
  if (index !== lastIdx) return null;
  const curr = rows[index]?.[seriesKey];
  if (curr == null || !Number.isFinite(curr)) return null;
  const prev = rows[index - 1]?.[seriesKey];
  const yoy = fmtYoyPct(curr, prev);
  const cx = (x ?? 0) + (width ?? 0) / 2;
  const cy = (y ?? 0) - 6;
  const yoyColor = yoy && yoy.startsWith("-") ? "#f87171" : "#4ade80";
  return (
    <g style={{ pointerEvents: "none" }}>
      <text x={cx} y={cy} textAnchor="middle" fontSize={10} fontWeight={700} fill={color}
        fontFamily="var(--mono, ui-monospace, monospace)"
        style={{ paintOrder: "stroke", stroke: getChartColors().labelStroke, strokeWidth: 3, strokeLinejoin: "round" }}>
        {fmtUsdShort(curr)}
      </text>
      {yoy && (
        <text x={cx} y={cy - 11} textAnchor="middle" fontSize={8.5} fontWeight={600} fill={yoyColor}
          fontFamily="var(--mono, ui-monospace, monospace)"
          style={{ paintOrder: "stroke", stroke: getChartColors().labelStroke, strokeWidth: 3, strokeLinejoin: "round" }}>
          {yoy}
        </text>
      )}
    </g>
  );
}

/** Right-of-endpoint label for a line series. */
function LatestPointLabel({ x, y, index, rows, seriesKey, color }: any) {
  const lastIdx = rows.length - 1;
  if (index !== lastIdx) return null;
  const v = rows[index]?.[seriesKey];
  if (v == null || !Number.isFinite(v)) return null;
  return (
    <g style={{ pointerEvents: "none" }}>
      <text x={(x ?? 0) + 6} y={(y ?? 0) + 4} fontSize={10} fontWeight={700} fill={color}
        fontFamily="var(--mono, ui-monospace, monospace)"
        style={{ paintOrder: "stroke", stroke: getChartColors().labelStroke, strokeWidth: 3, strokeLinejoin: "round" }}>
        {fmtUsdShort(v)}
      </text>
    </g>
  );
}
