"use client";

/**
 * BalanceSheetTrajectoryChart — two-line chart (cash, total debt) plus
 * a derived net-debt line. Phase A (2026-05-16).
 *
 * Tells the financial-position story: is the company building cash or
 * burning it? Levering up or paying down? Net debt going negative
 * (net cash position) signals balance-sheet strength; rising leverage
 * signals risk.
 *
 * Net debt = total_debt - cash. Positive = leverage; negative = net cash.
 */

import React, { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ConsolidatedFinancialsHistory } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { getAxisStyle, getChartColors } from "@/components/charts/theme";
import { balanceSheetCaption } from "./captionHelpers";

export type BalanceSheetTrajectoryChartProps = {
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

const SERIES = [
  { key: "cash" as const, label: "Cash & equivalents", color: "#4ade80" },
  { key: "total_debt" as const, label: "Total debt", color: "#f87171" },
  { key: "net_debt" as const, label: "Net debt", color: "#fbbf24" },
];

export function BalanceSheetTrajectoryChart({ data }: BalanceSheetTrajectoryChartProps) {
  const isMobile = useIsMobile();
  const annual = data?.annual || [];

  const rows = useMemo(() => {
    return annual.map((r) => {
      const cash = r.cash;
      const debt = r.total_debt;
      const netDebt = cash != null && debt != null ? debt - cash : null;
      return {
        fyLabel: `FY${r.fy}`,
        cash,
        total_debt: debt,
        net_debt: netDebt,
      };
    });
  }, [annual]);

  // Need ≥2 periods AND at least one series with ≥2 non-null values
  const hasSeries = SERIES.some(
    (s) => rows.filter((r) => (r as any)[s.key] != null).length >= 2,
  );
  if (rows.length < 2 || !hasSeries) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Balance sheet over time" />
        <EmptyState label="Not enough balance-sheet history to show a trajectory." />
      </div>
    );
  }

  const cc = getChartColors();
  const ax = getAxisStyle();
  const latest = rows[rows.length - 1];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Balance sheet over time"
        hint={`${rows.length} fiscal years`}
        caption={balanceSheetCaption(annual)}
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
        <div style={{ width: "100%", height: isMobile ? 200 : 260 }}>
          <ResponsiveContainer>
            <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="fyLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={64}
              />
              <ReferenceLine y={0} stroke={cc.referenceLine} strokeDasharray="2 2" />
              <Tooltip cursor={{ stroke: cc.cursor }} content={<BSTooltip />} />
              {SERIES.map((s) => (
                <Line
                  key={s.key}
                  dataKey={s.key}
                  stroke={s.color}
                  strokeWidth={2}
                  dot={{ fill: s.color, r: 3 }}
                  connectNulls
                  isAnimationActive={false}
                />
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
            const v = (latest as any)?.[s.key];
            return (
              <span
                key={s.key}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem", color: "var(--text)" }}
              >
                <span style={{ width: 10, height: 10, borderRadius: 2, background: s.color }} />
                <span style={{ fontWeight: 500 }}>{s.label}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtUsdShort(v)}
                </span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function BSTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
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
          return (
            <div
              key={p.dataKey}
              style={{ display: "grid", gridTemplateColumns: "10px 1fr auto", gap: 8, alignItems: "center" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: p.color }} />
              <span>{series?.label || p.dataKey}</span>
              <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>
                {fmtUsdShort(p.value)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
