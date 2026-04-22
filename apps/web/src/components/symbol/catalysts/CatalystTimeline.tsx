"use client";

/**
 * CatalystTimeline — horizontal SVG timeline (today → +180 days).
 *
 * Dots for each catalyst, sized by thesis_relevance, colored by type.
 * Vertical "today" line + quarter-boundary ticks. Click a dot →
 * expands a detail row below.
 */

import React, { useState } from "react";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { CitationPill } from "../shared/CitationPill";

export type CatalystTimelineItem = {
  date?: string | null;
  type?: string | null;
  title?: string | null;
  description?: string | null;
  days_out?: number | null;
  source?: string | null;
  /** Phase 7.25/B2 — human label for the provenance pill
   *  (e.g. "Earnings calendar", "LA verdict"). */
  source_label?: string | null;
  /** Phase 7.25/B2 — clickable URL when the source has a public page
   *  (Yahoo Finance earnings page for earnings events, press release
   *  URL for 8-K-derived rows). Null = non-clickable cite. */
  source_url?: string | null;
  thesis_relevance?: "high" | "medium" | "low" | string | null;
};

export type CatalystTimelineProps = {
  items: CatalystTimelineItem[];
  daysSpan?: number;
};

const TYPE_COLOR: Record<string, string> = {
  earnings: "#1A8FD4",
  regulatory: "#fb923c",
  product: "#a78bfa",
  product_launch: "#a78bfa",
  event: "#4ade80",
  other: "#9ca3af",
};

const WIDTH = 780;
const HEIGHT = 140;
const PAD_L = 50;
const PAD_R = 20;
const PAD_T = 30;
const RAIL_Y = 90;

export function CatalystTimeline({ items, daysSpan = 180 }: CatalystTimelineProps) {
  const [expanded, setExpanded] = useState<CatalystTimelineItem | null>(null);

  const visible = (items || []).filter(
    (i) => typeof i.days_out === "number" && i.days_out >= 0 && (i.days_out as number) <= daysSpan,
  );

  if (visible.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Catalyst timeline" hint={`Next ${daysSpan} days`} />
        <EmptyState label="No scheduled catalysts in the next 180 days." />
      </div>
    );
  }

  const plotW = WIDTH - PAD_L - PAD_R;
  const dayToX = (d: number) => PAD_L + (d / daysSpan) * plotW;

  // Quarter boundary ticks (every ~90 days)
  const qBoundaries = [90, 180].filter((d) => d <= daysSpan);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Catalyst timeline" hint={`Next ${daysSpan} days`} />
      <div
        style={{
          padding: "14px 8px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          overflowX: "auto",
        }}
      >
        <svg width={WIDTH} height={HEIGHT} viewBox={`0 0 ${WIDTH} ${HEIGHT}`}>
          {/* Rail */}
          <line
            x1={PAD_L}
            y1={RAIL_Y}
            x2={WIDTH - PAD_R}
            y2={RAIL_Y}
            stroke="var(--border, rgba(255,255,255,0.2))"
            strokeWidth={2}
          />
          {/* Today marker */}
          <line
            x1={PAD_L}
            y1={RAIL_Y - 20}
            x2={PAD_L}
            y2={RAIL_Y + 20}
            stroke="var(--text, #e8eaed)"
            strokeWidth={2}
          />
          <text x={PAD_L} y={RAIL_Y + 36} textAnchor="middle" fontSize={10} fill="var(--text)" fontWeight={600}>
            Today
          </text>
          {/* Quarter boundaries */}
          {qBoundaries.map((d) => (
            <g key={d}>
              <line
                x1={dayToX(d)}
                y1={RAIL_Y - 8}
                x2={dayToX(d)}
                y2={RAIL_Y + 8}
                stroke="var(--border, rgba(255,255,255,0.2))"
                strokeDasharray="2 2"
              />
              <text x={dayToX(d)} y={RAIL_Y + 24} textAnchor="middle" fontSize={9} fill="var(--muted)">
                +{d}d
              </text>
            </g>
          ))}

          {/* Catalyst dots */}
          {visible.map((c, i) => {
            const x = dayToX(c.days_out as number);
            const color = TYPE_COLOR[String(c.type || "other").toLowerCase()] || "#9ca3af";
            const r =
              c.thesis_relevance === "high"
                ? 9
                : c.thesis_relevance === "low"
                ? 5
                : 7;
            const isActive = expanded?.date === c.date && expanded?.title === c.title;
            return (
              <g key={i} style={{ cursor: "pointer" }} onClick={() => setExpanded(isActive ? null : c)}>
                <circle
                  cx={x}
                  cy={RAIL_Y}
                  r={isActive ? r + 3 : r}
                  fill={color}
                  stroke="var(--bg)"
                  strokeWidth={2}
                  opacity={isActive ? 1 : 0.9}
                />
                <text
                  x={x}
                  y={RAIL_Y - r - 8}
                  textAnchor="middle"
                  fontSize={9}
                  fill="var(--muted)"
                >
                  {c.days_out}d
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {expanded && (
        <div
          style={{
            padding: "12px 14px",
            background: "var(--card2, #1a1c20)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 8,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <div>
              <div style={{ fontSize: "0.84rem", fontWeight: 700, color: "var(--text)" }}>
                {expanded.title}
              </div>
              <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>
                {expanded.date} · in {expanded.days_out} days
                {expanded.type ? ` · ${expanded.type}` : ""}
              </div>
            </div>
            <button
              onClick={() => setExpanded(null)}
              style={{
                background: "transparent",
                border: "none",
                color: "var(--muted)",
                cursor: "pointer",
                fontSize: "0.78rem",
              }}
            >
              Close
            </button>
          </div>
          {expanded.description && (
            <div style={{ fontSize: "0.78rem", color: "var(--text)", marginTop: 6, lineHeight: 1.5 }}>
              {expanded.description}
            </div>
          )}
          {(expanded.source_label || expanded.source_url) && (
            <div style={{ marginTop: 10, display: "flex", alignItems: "center", gap: 6 }}>
              <span
                style={{
                  fontSize: "0.58rem",
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  color: "var(--muted)",
                  fontWeight: 700,
                }}
              >
                Source
              </span>
              <CitationPill
                label={expanded.source_label || expanded.source || "calendar"}
                tooltip={
                  expanded.source_url
                    ? `Opens ${expanded.source_label || "source"} in new tab`
                    : `${expanded.source_label || expanded.source || "calendar"} (no public URL)`
                }
                url={expanded.source_url || undefined}
                compact
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
