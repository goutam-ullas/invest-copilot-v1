"use client";

/**
 * SegmentRevenueTrend — vertical stacked bar chart, one stacked bar per
 * fiscal period, segments stacked within. Reads the same
 * `segments.history` payload as SegmentMixTrend, but renders absolute
 * dollar revenue (not % mix) on a time axis.
 *
 * Layout shipped 2026-05-16. Answers the question "is segment X's
 * absolute revenue growing or shrinking over time?" — which the donut
 * (latest only) and the % mix-trend chart can't.
 *
 * Earnings per segment (operating income / EBITDA) will be added as a
 * second series when the 10-K MD&A extractor lands. The column already
 * exists on `company_segments`; just NULL today because FMP doesn't
 * segment income.
 */

import React, { useMemo, useState } from "react";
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
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { colorForSegment } from "./segmentPalette";
import { getAxisStyle, getChartColors } from "@/components/charts/theme";
import { segmentRevenueTrendCaption } from "./captionHelpers";

export type SegmentRevenueTrendProps = {
  history?: SegmentHistory;
};

function fmtUsdShort(v: number): string {
  if (!Number.isFinite(v) || v === 0) return "$0";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(0)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(0)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

function formatPeriod(periodEnd: string): string {
  // periodEnd is an ISO date like "2024-12-31". Render as "FY2024" for
  // year-ends, "Q4 2024" for quarter-ends. Heuristic: month==12 ⇒ FY.
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(periodEnd);
  if (!m) return periodEnd;
  const yr = m[1];
  const mo = parseInt(m[2], 10);
  if (mo === 12) return `FY${yr}`;
  const q = Math.ceil(mo / 3);
  return `Q${q} ${yr}`;
}

type ChartRow = {
  period: string;        // periodEnd ISO date (key)
  periodLabel: string;   // pretty label for the x-axis
  total: number;
  [segName: string]: number | string;
};

export function SegmentRevenueTrend({ history }: SegmentRevenueTrendProps) {
  const isMobile = useIsMobile();

  const periods = useMemo(
    () => (history ? Object.keys(history).sort() : []),
    [history],
  );

  const allSegments = useMemo(() => {
    const set = new Set<string>();
    periods.forEach((p) => history?.[p]?.forEach((s) => set.add(s.name)));
    return Array.from(set).sort();
  }, [history, periods]);

  const data = useMemo<ChartRow[]>(() => {
    return periods.map((p) => {
      const rows = history?.[p] || [];
      const total = rows.reduce((s, r) => s + (r.revenue || 0), 0);
      const obj: ChartRow = {
        period: p,
        periodLabel: formatPeriod(p),
        total,
      };
      // Fill every segment so recharts shows 0 (not undefined) for missing
      for (const segName of allSegments) obj[segName] = 0;
      for (const r of rows) {
        obj[r.name] = (obj[r.name] as number) + (r.revenue || 0);
      }
      return obj;
    });
  }, [periods, allSegments, history]);

  // Need at least 2 periods for a trend chart to be meaningful.
  if (!history || periods.length < 2) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Segment revenue over time" />
        <EmptyState label="No multi-period segment history available." />
      </div>
    );
  }

  // Latest-period totals for the legend.
  const latestRow = data[data.length - 1];
  const cc = getChartColors();
  const ax = getAxisStyle();

  // 2026-05-16 (Phase H2) — single-segment footer. When a company
  // reports as a SINGLE reportable segment (e.g. AAPL: "Apple") and
  // discloses revenue by product/geography but no operating income at
  // the segment level, the SegmentOperatingIncomeTrend + Margin charts
  // silently absent. Surface a one-line explanation under THIS chart
  // so users understand why the deeper segment story isn't there.
  const segmentHasAnyOp = periods.some((p) =>
    (history?.[p] || []).some((r) => r.operating_income != null),
  );
  const showSingleSegmentFooter =
    !segmentHasAnyOp && periods.length >= 3 && allSegments.length >= 2;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Segment revenue over time"
        hint={`${periods.length} periods`}
        caption={segmentRevenueTrendCaption(history)}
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
        <div style={{ width: "100%", height: isMobile ? 200 : 280 }}>
          <ResponsiveContainer>
            <BarChart
              data={data}
              margin={{ top: 8, right: 12, bottom: 4, left: 0 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                vertical={false}
                stroke={cc.grid}
              />
              <XAxis
                dataKey="periodLabel"
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
              />
              <YAxis
                tickFormatter={(v: number) => fmtUsdShort(v)}
                tick={ax.tick}
                axisLine={ax.axisLine}
                tickLine={ax.tickLine}
                width={56}
              />
              <Tooltip
                cursor={{ fill: cc.cursor }}
                content={<SegmentTooltip allSegments={allSegments} />}
              />
              {allSegments.map((seg) => (
                <Bar
                  key={seg}
                  dataKey={seg}
                  stackId="rev"
                  fill={colorForSegment(seg, allSegments)}
                  // Recharts renders the top-most bar's radius — we want
                  // it on whichever segment is the visual top of the stack.
                  // Recharts handles this for stacked bars by default when
                  // radius is set on every Bar; keeping it 0 is cleaner.
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>

        {/* Legend with latest-period dollar values */}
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
            const latestVal = (latestRow[seg] as number) || 0;
            return (
              <span
                key={seg}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  fontSize: "0.72rem",
                  color: "var(--text)",
                }}
              >
                <span
                  style={{
                    width: 10,
                    height: 10,
                    borderRadius: 2,
                    background: colorForSegment(seg, allSegments),
                    flexShrink: 0,
                  }}
                />
                <span style={{ fontWeight: 500 }}>{seg}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtUsdShort(latestVal)}
                </span>
              </span>
            );
          })}
        </div>

        {showSingleSegmentFooter && (
          <div
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              paddingTop: 4,
              borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
            }}
          >
            This company reports as a single consolidated segment for operating
            income. Revenue is disclosed by product/geography only — no
            per-segment OI or margin to chart.
          </div>
        )}
      </div>
    </div>
  );
}

// Styled tooltip matching Jargon / sensitivity-chart card style.
function SegmentTooltip({
  active,
  payload,
  label,
  allSegments,
}: any & { allSegments: readonly string[] }) {
  if (!active || !payload || payload.length === 0) return null;
  // payload is [{ dataKey, value, color, payload: { ... } }, ...]
  // Sort entries by descending value so the dominant segment is on top.
  const total = payload.reduce((s: number, p: any) => s + (p.value || 0), 0);
  const entries = [...payload]
    .filter((p) => typeof p.value === "number" && p.value > 0)
    .sort((a, b) => b.value - a.value);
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
              style={{
                display: "grid",
                gridTemplateColumns: "10px 1fr auto auto",
                gap: 8,
                alignItems: "center",
              }}
            >
              <span
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 2,
                  background: p.color,
                }}
              />
              <span style={{ color: "var(--text)" }}>{p.dataKey}</span>
              <span
                className="rd-num"
                style={{
                  color: "var(--muted)",
                  fontVariantNumeric: "tabular-nums",
                  fontSize: "0.72rem",
                }}
              >
                {pct.toFixed(1)}%
              </span>
              <span
                className="rd-num"
                style={{
                  color: "var(--text)",
                  fontVariantNumeric: "tabular-nums",
                  fontWeight: 600,
                  textAlign: "right",
                  minWidth: 56,
                }}
              >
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
          fontSize: "0.78rem",
        }}
      >
        <span>Total</span>
        <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums" }}>
          {fmtUsdShort(total)}
        </span>
      </div>
    </div>
  );
}
