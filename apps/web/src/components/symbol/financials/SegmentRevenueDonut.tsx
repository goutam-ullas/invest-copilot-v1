"use client";

/**
 * SegmentRevenueDonut — Phase 7 PR3 PieChart for latest-period
 * segment revenue mix.
 */

import React from "react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { CompanySegmentRow } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { CitationPill } from "../shared/CitationPill";
import { useIsMobile } from "@/lib/useIsMobile";

export type SegmentRevenueDonutProps = {
  segments: CompanySegmentRow[];
};

const PALETTE = [
  "#1A8FD4",
  "#4ade80",
  "#a78bfa",
  "#fbbf24",
  "#22d3ee",
  "#fb7185",
  "#84cc16",
  "#f472b6",
];

export function SegmentRevenueDonut({ segments }: SegmentRevenueDonutProps) {
  const isMobile = useIsMobile();
  if (!segments || segments.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Segment revenue mix" />
        <EmptyState label="No segment breakdown available for this symbol." />
      </div>
    );
  }

  const data = segments.map((s, i) => ({
    name: s.name,
    value: s.current_revenue,
    color: PALETTE[i % PALETTE.length],
    fraction: s.fraction_of_revenue,
  }));
  const fy = segments[0]?.fy;
  const fp = segments[0]?.fp;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Segment revenue mix"
        hint={fy ? `${fp || "FY"} ${fy}` : undefined}
      />
      {fy && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.66rem", color: "var(--muted)" }}>
          <span>Source:</span>
          <CitationPill
            label={`10-K · ${fp || "FY"} ${fy}`}
            tooltip={`Revenue segmentation as reported in the ${fp || "FY"} ${fy} 10-K. Pulled via FMP segmentation feed.`}
            compact
          />
        </div>
      )}
      <div
        style={{
          padding: isMobile ? "12px" : "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "220px 1fr",
          gap: isMobile ? 12 : 18,
          alignItems: "center",
          justifyItems: isMobile ? "center" : "stretch",
        }}
      >
        <div style={{ width: isMobile ? 180 : 220, height: isMobile ? 180 : 220 }}>
          <ResponsiveContainer>
            <PieChart>
              <Pie
                data={data}
                dataKey="value"
                nameKey="name"
                innerRadius={55}
                outerRadius={95}
                paddingAngle={2}
                stroke="var(--bg, #0a0b0d)"
                strokeWidth={2}
              >
                {data.map((entry, i) => (
                  <Cell key={i} fill={entry.color} />
                ))}
              </Pie>
              <Tooltip
                contentStyle={{
                  background: "var(--card2, #1a1c20)",
                  border: "1px solid var(--border, rgba(255,255,255,0.1))",
                  borderRadius: 8,
                  fontSize: "0.74rem",
                }}
                formatter={(value: any, name: any, data: any) => {
                  const frac = data?.payload?.fraction;
                  return [
                    `$${(Number(value) / 1e9).toFixed(1)}B (${((frac || 0) * 100).toFixed(1)}%)`,
                    name,
                  ];
                }}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6, width: "100%" }}>
          {data.map((d, i) => (
            <div
              key={i}
              style={{
                display: "grid",
                gridTemplateColumns: "14px 1fr auto auto",
                gap: 10,
                alignItems: "center",
                fontSize: "0.78rem",
              }}
            >
              <div
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 2,
                  background: d.color,
                }}
              />
              <span style={{ color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis" }}>
                {d.name}
              </span>
              <span
                style={{
                  color: "var(--muted)",
                  fontSize: "0.72rem",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                ${(d.value / 1e9).toFixed(1)}B
              </span>
              <span
                style={{
                  color: "var(--text)",
                  fontWeight: 700,
                  fontVariantNumeric: "tabular-nums",
                  minWidth: 48,
                  textAlign: "right",
                }}
              >
                {((d.fraction || 0) * 100).toFixed(0)}%
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
