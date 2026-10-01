"use client";

/**
 * SegmentCapexTrend — Phase D (2026-05-16). Vertical stacked bars of
 * capital expenditures per segment per fiscal year. Reads the `capex`
 * field populated by the Phase C Haiku extractor.
 *
 * Where companies report capex at the segment level, the mix often
 * diverges sharply from the revenue mix — it's where management is
 * placing forward bets, not where current sales come from. e.g.
 * Amazon plowing the lion's share of capex into AWS even as
 * North America still drives most revenue.
 *
 * Renders silently absent when no rows have capex populated.
 */

import React, { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { SegmentHistory } from "@/lib/symbolTypes";
import { SectionHeader } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { colorForSegment } from "./segmentPalette";
import { getAxisStyle, getChartColors } from "@/components/charts/theme";
import { segmentCapexCaption } from "./captionHelpers";

export type SegmentCapexTrendProps = {
  history?: SegmentHistory;
};

function fmtUsdShort(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (v === 0) return "$0";
  const abs = Math.abs(v);
  if (abs >= 1e12) return `$${(abs / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `$${(abs / 1e6).toFixed(0)}M`;
  return `$${abs.toFixed(0)}`;
}

function formatPeriod(periodEnd: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(periodEnd);
  if (!m) return periodEnd;
  const yr = m[1];
  const mo = parseInt(m[2], 10);
  if (mo === 12) return `FY${yr}`;
  return `Q${Math.ceil(mo / 3)} ${yr}`;
}

type ChartRow = {
  period: string;
  periodLabel: string;
  total: number | null;
  [segName: string]: number | string | null;
};

export function SegmentCapexTrend({ history }: SegmentCapexTrendProps) {
  const isMobile = useIsMobile();

  const periods = useMemo(() => (history ? Object.keys(history).sort() : []), [history]);

  const allSegments = useMemo(() => {
    const set = new Set<string>();
    periods.forEach((p) =>
      history?.[p]?.forEach((s) => {
        if (s.capex != null && s.capex > 0) set.add(s.name);
      }),
    );
    return Array.from(set).sort();
  }, [history, periods]);

  const data = useMemo<ChartRow[]>(() => {
    return periods.map((p) => {
      const rows = history?.[p] || [];
      const obj: ChartRow = { period: p, periodLabel: formatPeriod(p), total: null };
      for (const segName of allSegments) obj[segName] = null;
      let total = 0;
      let hasTotal = false;
      for (const r of rows) {
        const v = r.capex;
        if (v != null && allSegments.includes(r.name)) {
          const previous = typeof obj[r.name] === "number" ? obj[r.name] as number : 0;
          obj[r.name] = previous + v;
          total += v;
          hasTotal = true;
        }
      }
      obj.total = hasTotal ? total : null;
      return obj;
    });
  }, [periods, allSegments, history]);

  if (periods.length < 2 || allSegments.length === 0) return null;

  const cc = getChartColors();
  const ax = getAxisStyle();
  const latestRow = data[data.length - 1];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Segment capex over time"
        hint={`${periods.length} periods`}
        caption={segmentCapexCaption(history)}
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
            <BarChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="periodLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={56}
              />
              <Tooltip cursor={{ fill: cc.cursor }} content={<CapexTooltip />} />
              {allSegments.map((seg) => (
                <Bar
                  key={seg}
                  dataKey={seg}
                  stackId="capex"
                  fill={colorForSegment(seg, allSegments)}
                />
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
          {allSegments.map((seg) => {
            const latestVal = typeof latestRow[seg] === "number" ? latestRow[seg] as number : null;
            return (
              <span
                key={seg}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem", color: "var(--text)" }}
              >
                <span style={{ width: 10, height: 10, borderRadius: 2, background: colorForSegment(seg, allSegments) }} />
                <span style={{ fontWeight: 500 }}>{seg}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtUsdShort(latestVal)}
                </span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function CapexTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  const total = payload.reduce((s: number, p: any) => s + (p.value || 0), 0);
  const entries = [...payload].filter((p) => typeof p.value === "number" && p.value > 0).sort((a, b) => b.value - a.value);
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
        {entries.map((p: any) => {
          const pct = total > 0 ? (p.value / total) * 100 : 0;
          return (
            <div
              key={p.dataKey}
              style={{ display: "grid", gridTemplateColumns: "10px 1fr auto auto", gap: 8, alignItems: "center" }}
            >
              <span style={{ width: 10, height: 10, borderRadius: 2, background: p.color }} />
              <span>{p.dataKey}</span>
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
        <span>Total capex</span>
        <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums" }}>{fmtUsdShort(total)}</span>
      </div>
    </div>
  );
}
