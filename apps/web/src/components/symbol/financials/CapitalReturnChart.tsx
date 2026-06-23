"use client";

/**
 * CapitalReturnChart — Phase B (2026-05-16). Stacked vertical bars
 * showing dividends paid + buybacks per fiscal year. Both stacked
 * because both are forms of cash returned to shareholders, and the
 * total tells you the absolute commitment.
 *
 * Data: `dividends_paid` and `buybacks_paid` from
 * `company_facts_canonical` (XBRL). Stored as positive magnitudes.
 *
 * Note: companies switch between dividend and buyback over time
 * (e.g. tech firms heavily favor buybacks); the stacked view makes
 * that mix shift obvious.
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
import type { ConsolidatedFinancialsHistory } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { getAxisStyle, getChartColors, getYAxisWidth } from "@/components/charts/theme";
import { capitalReturnCaption } from "./captionHelpers";

export type CapitalReturnChartProps = {
  data?: ConsolidatedFinancialsHistory | null;
};

const SERIES = [
  { key: "dividends_paid" as const, label: "Dividends", color: "#1A8FD4" },
  { key: "buybacks_paid" as const, label: "Buybacks", color: "#a78bfa" },
];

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

export function CapitalReturnChart({ data }: CapitalReturnChartProps) {
  const isMobile = useIsMobile();
  const annual = data?.annual || [];

  const rows = useMemo(() => {
    return annual.map((r) => ({
      fyLabel: `FY${r.fy}`,
      dividends_paid: r.dividends_paid ?? 0,
      buybacks_paid: r.buybacks_paid ?? 0,
      total: (r.dividends_paid ?? 0) + (r.buybacks_paid ?? 0),
    }));
  }, [annual]);

  // Need at least 2 periods with at least one form of capital return
  const hasReturn = rows.filter((r) => r.dividends_paid > 0 || r.buybacks_paid > 0).length >= 2;
  if (!hasReturn) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Capital returned to shareholders" />
        <EmptyState label="No dividend or buyback history available." />
      </div>
    );
  }

  const cc = getChartColors();
  const ax = getAxisStyle();
  const latest = rows[rows.length - 1];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Capital returned to shareholders"
        hint={`${rows.length} fiscal years`}
        caption={capitalReturnCaption(annual)}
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
            <BarChart data={rows} margin={{ top: 28, right: 12, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="fyLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={getYAxisWidth("money", isMobile)}
              />
              <Tooltip cursor={false} content={<CRTooltip />} wrapperStyle={{ zIndex: 1000, outline: "none" }} />
              {SERIES.map((s, i) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  stackId="cr"
                  fill={s.color}
                  maxBarSize={48}
                >
                  {/* Label only on the TOP of the stack (the last
                      series rendered). The label shows the TOTAL
                      capital return (dividends + buybacks), not just
                      this segment, because that's the meaningful
                      headline number for a stacked chart. */}
                  {i === SERIES.length - 1 && (
                    <LabelList
                      dataKey={s.key}
                      content={(props: any) => (
                        <LatestStackTotalLabel
                          {...props}
                          rows={rows}
                        />
                      )}
                    />
                  )}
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
              key={s.key}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: s.color }} />
              <span style={{ fontWeight: 500, color: "var(--text)" }}>{s.label}</span>
              <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                {fmtUsdShort((latest as any)[s.key])}
              </span>
            </span>
          ))}
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem" }}>
            <span style={{ fontWeight: 500, color: "var(--muted)" }}>Total returned</span>
            <span className="rd-num" style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums", fontWeight: 700 }}>
              {fmtUsdShort(latest.total)}
            </span>
          </span>
        </div>
      </div>
    </div>
  );
}

function CRTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  const total = payload.reduce((s: number, p: any) => s + (p.value || 0), 0);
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
        {payload.map((p: any) => {
          const series = SERIES.find((s) => s.key === p.dataKey);
          const pct = total > 0 ? (p.value / total) * 100 : 0;
          return (
            <div
              key={p.dataKey}
              style={{ display: "grid", gridTemplateColumns: "10px 1fr auto auto", gap: 8, alignItems: "center" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: p.color }} />
              <span>{series?.label || p.dataKey}</span>
              <span className="rd-num" style={{ color: "var(--muted)", fontSize: "0.72rem", fontVariantNumeric: "tabular-nums" }}>
                {pct.toFixed(0)}%
              </span>
              <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600, minWidth: 56, textAlign: "right" }}>
                {fmtUsdShort(p.value)}
              </span>
            </div>
          );
        })}
      </div>
      <div
        style={{
          marginTop: 8,
          paddingTop: 6,
          borderTop: "1px solid var(--border)",
          display: "flex",
          justifyContent: "space-between",
          fontWeight: 700,
        }}
      >
        <span>Total</span>
        <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums" }}>{fmtUsdShort(total)}</span>
      </div>
    </div>
  );
}

function fmtYoyPct(curr: number, prev: number | null | undefined): string | null {
  if (prev == null || !Number.isFinite(prev) || prev === 0) return null;
  const pct = ((curr - prev) / Math.abs(prev)) * 100;
  if (!Number.isFinite(pct)) return null;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(0)}%`;
}

/** Label above the top of a stacked bar showing the TOTAL capital
 *  return (dividends + buybacks) + YoY%. Renders on the latest year
 *  only. Receives the position of the top segment via Recharts; we
 *  add the segment's own bar height so the label sits ABOVE the full
 *  stack rather than above the top segment. */
function LatestStackTotalLabel({ x, y, width, index, rows }: any) {
  const lastIdx = rows.length - 1;
  if (index !== lastIdx) return null;
  const row = rows[index];
  const prevRow = rows[index - 1];
  if (!row) return null;
  const total = (row.dividends_paid || 0) + (row.buybacks_paid || 0);
  if (!total || !Number.isFinite(total)) return null;
  const prevTotal = prevRow
    ? (prevRow.dividends_paid || 0) + (prevRow.buybacks_paid || 0)
    : null;
  const yoy = fmtYoyPct(total, prevTotal);
  const cx = (x ?? 0) + (width ?? 0) / 2;
  const cy = (y ?? 0) - 6;
  const yoyColor = yoy && yoy.startsWith("-") ? "#f87171" : "#4ade80";
  return (
    <g style={{ pointerEvents: "none" }}>
      <text x={cx} y={cy} textAnchor="middle" fontSize={10} fontWeight={700} fill="#e8eaed"
        fontFamily="var(--mono, ui-monospace, monospace)"
        style={{ paintOrder: "stroke", stroke: getChartColors().labelStroke, strokeWidth: 3, strokeLinejoin: "round" }}>
        {fmtUsdShort(total)}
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
