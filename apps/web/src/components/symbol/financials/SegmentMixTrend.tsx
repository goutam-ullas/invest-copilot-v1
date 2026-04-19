"use client";

/**
 * SegmentMixTrend — Phase 7 PR3 stacked horizontal bars, one per period,
 * showing segment revenue mix shift over time.
 */

import React, { useMemo } from "react";
import type { SegmentHistory } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";

export type SegmentMixTrendProps = {
  history?: SegmentHistory;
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

export function SegmentMixTrend({ history }: SegmentMixTrendProps) {
  const periods = history ? Object.keys(history).sort() : []; // ascending (oldest → newest)
  const allSegments = useMemo(() => {
    const set = new Set<string>();
    periods.forEach((p) => history?.[p]?.forEach((s) => set.add(s.name)));
    return Array.from(set).sort();
  }, [history, periods]);

  if (!history || periods.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Segment mix over time" />
        <EmptyState label="No multi-period segment history available." />
      </div>
    );
  }

  // Assign each segment a color by index
  const colorForSeg = (name: string) => {
    const idx = allSegments.indexOf(name);
    return PALETTE[idx % PALETTE.length];
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Segment mix over time" hint={`${periods.length} periods`} />
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        {periods.map((p) => {
          const rows = history[p] || [];
          const total = rows.reduce((s, r) => s + (r.revenue || 0), 0) || 1;
          return (
            <div
              key={p}
              style={{
                display: "grid",
                gridTemplateColumns: "90px 1fr 70px",
                gap: 10,
                alignItems: "center",
              }}
            >
              <span
                style={{
                  fontSize: "0.7rem",
                  color: "var(--muted)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {p}
              </span>
              <div
                style={{
                  display: "flex",
                  gap: 1,
                  height: 22,
                  borderRadius: 4,
                  overflow: "hidden",
                  background: "var(--border, rgba(255,255,255,0.06))",
                }}
              >
                {rows.map((r, i) => {
                  const frac = (r.revenue || 0) / total;
                  return (
                    <div
                      key={r.name + i}
                      title={`${r.name}: $${(r.revenue / 1e9).toFixed(1)}B (${(frac * 100).toFixed(1)}%)`}
                      style={{
                        flexBasis: `${frac * 100}%`,
                        background: colorForSeg(r.name),
                      }}
                    />
                  );
                })}
              </div>
              <span
                style={{
                  fontSize: "0.68rem",
                  color: "var(--text)",
                  textAlign: "right",
                  fontVariantNumeric: "tabular-nums",
                  fontWeight: 600,
                }}
              >
                ${(total / 1e9).toFixed(1)}B
              </span>
            </div>
          );
        })}

        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            marginTop: 10,
            paddingTop: 10,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.08))",
          }}
        >
          {allSegments.map((name) => (
            <span
              key={name}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                fontSize: "0.66rem",
                color: "var(--text)",
              }}
            >
              <span
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: 2,
                  background: colorForSeg(name),
                }}
              />
              {name}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
