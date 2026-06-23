"use client";

/**
 * SegmentMarginTrend — Phase C (2026-05-16). Multi-line chart of
 * operating margin per segment over time. Derived: operating_income /
 * revenue for each (segment, period). Lines (not bars) because
 * margins are intensive metrics — they don't sum, they trend.
 *
 * The story this chart tells: which segments have structurally better
 * economics, and how those margins are evolving. A growing low-margin
 * segment can drag the consolidated number even when total profit
 * looks fine; this chart surfaces that.
 */

import React, { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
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
import { segmentMarginCaption } from "./captionHelpers";

export type SegmentMarginTrendProps = {
  history?: SegmentHistory;
};

function formatPeriod(periodEnd: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(periodEnd);
  if (!m) return periodEnd;
  const yr = m[1];
  const mo = parseInt(m[2], 10);
  if (mo === 12) return `FY${yr}`;
  return `Q${Math.ceil(mo / 3)} ${yr}`;
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(1)}%`;
}

type ChartRow = {
  period: string;
  periodLabel: string;
  [segName: string]: number | string | null;
};

export function SegmentMarginTrend({ history }: SegmentMarginTrendProps) {
  const isMobile = useIsMobile();
  const periods = useMemo(() => (history ? Object.keys(history).sort() : []), [history]);

  // Only include segments where BOTH revenue and op_income exist in ≥2 periods.
  const allSegments = useMemo(() => {
    const counts: Record<string, number> = {};
    periods.forEach((p) =>
      history?.[p]?.forEach((s) => {
        if (s.operating_income != null && s.revenue) {
          counts[s.name] = (counts[s.name] ?? 0) + 1;
        }
      }),
    );
    return Object.keys(counts)
      .filter((n) => counts[n] >= 2)
      .sort();
  }, [history, periods]);

  const data = useMemo<ChartRow[]>(() => {
    return periods.map((p) => {
      const rows = history?.[p] || [];
      const obj: ChartRow = { period: p, periodLabel: formatPeriod(p) };
      for (const segName of allSegments) {
        const r = rows.find((x) => x.name === segName);
        if (r && r.operating_income != null && r.revenue) {
          obj[segName] = r.operating_income / r.revenue;
        } else {
          obj[segName] = null;
        }
      }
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
        title="Segment operating margin over time"
        hint={`${periods.length} periods`}
        caption={segmentMarginCaption(history)}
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
            <LineChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={cc.grid} />
              <XAxis dataKey="periodLabel" tick={ax.tick} axisLine={ax.axisLine} tickLine={ax.tickLine} />
              <YAxis
                tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={48}
              />
              <Tooltip cursor={{ stroke: cc.cursor }} content={<MarginTooltip />} />
              {allSegments.map((seg) => (
                <Line
                  key={seg}
                  dataKey={seg}
                  stroke={colorForSegment(seg, allSegments)}
                  strokeWidth={2}
                  dot={{ fill: colorForSegment(seg, allSegments), r: 3 }}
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
          {allSegments.map((seg) => {
            const v = latestRow?.[seg];
            return (
              <span
                key={seg}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.72rem", color: "var(--text)" }}
              >
                <span style={{ width: 10, height: 10, borderRadius: 2, background: colorForSegment(seg, allSegments) }} />
                <span style={{ fontWeight: 500 }}>{seg}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtPct(typeof v === "number" ? v : null)}
                </span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function MarginTooltip({ active, payload, label }: any) {
  if (!active || !payload || payload.length === 0) return null;
  const entries = [...payload].filter((p) => typeof p.value === "number").sort((a, b) => b.value - a.value);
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
        {entries.map((p: any) => (
          <div
            key={p.dataKey}
            style={{ display: "grid", gridTemplateColumns: "10px 1fr auto", gap: 8, alignItems: "center" }}
          >
            <span style={{ width: 10, height: 10, borderRadius: 2, background: p.color }} />
            <span>{p.dataKey}</span>
            <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>{fmtPct(p.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
