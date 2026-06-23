"use client";

/**
 * InformationalDisclosurePanel — Phase H4 follow-up (2026-05-17).
 *
 * Renders alternate-axis revenue breakdowns that companies disclose
 * outside the formal reportable-segment table (ASC 280). Examples:
 *
 *   • TSM: revenue mix by technology node (3nm / 5nm / 7nm / ...)
 *   • Foreign filers without rich FMP segment data
 *   • Single-segment-for-OI companies with informative product cuts
 *
 * Distinct from SegmentRevenueDonut: the rows here have NO operating
 * income or margin (the filing only discloses revenue mix), so the
 * panel reads as a complement to the reportable-segment view rather
 * than a substitute.
 *
 * Backed by `/engines/analyst/segments` → `informational` block.
 */

import React from "react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { CitationPill } from "../shared/CitationPill";
import { useIsMobile } from "@/lib/useIsMobile";
import { colorForSegment } from "./segmentPalette";

export type InformationalDisclosureRow = {
  name: string;
  current_revenue: number;
  fraction_of_revenue: number;
  fy?: number | null;
  fp?: string | null;
};

const _AXIS_LABEL: Record<string, string> = {
  technology: "Revenue by technology node",
  platform: "Revenue by end-market platform",
  product_line: "Revenue by product line",
  customer_type: "Revenue by customer type",
  channel: "Revenue by channel",
};

const _AXIS_CAPTION: Record<string, string> = {
  technology:
    "Process-node mix disclosed in MD&A. Not a reportable segment under ASC 280 — operating income is not broken out by node.",
  platform:
    "End-market application mix disclosed in MD&A. Informational only — not a reportable segment under ASC 280.",
  product_line:
    "Product-line mix disclosed in MD&A. Not a reportable operating segment — operating income reported on a consolidated basis.",
  customer_type:
    "Customer-type mix disclosed in MD&A. Informational only.",
  channel:
    "Channel mix disclosed in MD&A. Informational only.",
};

export type InformationalDisclosurePanelProps = {
  rows: InformationalDisclosureRow[];
  axis: string | null;
};

export function InformationalDisclosurePanel({ rows, axis }: InformationalDisclosurePanelProps) {
  const isMobile = useIsMobile();
  if (!rows || rows.length === 0) return null;

  const axisKey = (axis || "").toLowerCase();
  const title = _AXIS_LABEL[axisKey] || "Additional revenue disclosure";
  const caption = _AXIS_CAPTION[axisKey] || "Informational revenue cut disclosed in MD&A.";

  const allNames = rows.map((s) => s.name);
  const data = rows.map((s) => ({
    name: s.name,
    value: s.current_revenue,
    color: colorForSegment(s.name, allNames),
    fraction: s.fraction_of_revenue,
  }));
  const fy = rows[0]?.fy;
  const fp = rows[0]?.fp;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title={title}
        hint={fy ? `${fp || "FY"} ${fy}` : undefined}
        caption={caption}
      />
      {fy && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.66rem", color: "var(--muted)" }}>
          <span>Source:</span>
          <CitationPill
            label={`MD&A · ${fp || "FY"} ${fy}`}
            tooltip={`Revenue mix as disclosed in management's discussion. Extracted from the filing — not a formal ASC 280 reportable segment.`}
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
                formatter={(value: any, name: any, d: any) => {
                  const frac = d?.payload?.fraction;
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
                className="rd-num"
                style={{
                  color: "var(--muted)",
                  fontSize: "0.72rem",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                ${(d.value / 1e9).toFixed(1)}B
              </span>
              <span
                className="rd-num"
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
