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
import { useIsMobile } from "@/lib/useIsMobile";

export type CatalystTimelineItem = {
  date?: string | null;
  type?: string | null;
  title?: string | null;
  description?: string | null;
  days_out?: number | null;
  source?: string | null;
  /** Phase 7.25/B2 — human label for the provenance pill
   *  (e.g. "Earnings calendar", "Dawo Research"). */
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
  regulatory_decision: "#fb923c",
  product: "#a78bfa",
  product_launch: "#a78bfa",
  analyst_day: "#4ade80",
  investor_day: "#4ade80",
  guidance: "#fbbf24",
  event: "#4ade80",
  other: "#9ca3af",
};

// Phase 7.39 — human labels for the timeline legend + dot tooltip. A
// dot at "6d" is meaningless without what it *is*; the legend shows
// the color→type mapping and the tooltip names the individual event.
const TYPE_LABEL: Record<string, string> = {
  earnings: "Earnings",
  regulatory: "Regulatory",
  regulatory_decision: "Regulatory",
  product: "Product",
  product_launch: "Product",
  analyst_day: "Analyst day",
  investor_day: "Investor day",
  guidance: "Guidance",
  event: "Event",
  other: "Other",
};

function typeLabel(t: string | null | undefined): string {
  const k = String(t || "").toLowerCase();
  return TYPE_LABEL[k] || "Event";
}

function formatDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(String(iso).slice(0, 10));
    if (Number.isNaN(d.getTime())) return null;
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch {
    return null;
  }
}

const WIDTH = 780;
const HEIGHT = 140;
const PAD_L = 50;
const PAD_R = 20;
const PAD_T = 30;
const RAIL_Y = 90;

export function CatalystTimeline({ items, daysSpan = 180 }: CatalystTimelineProps) {
  const [expanded, setExpanded] = useState<CatalystTimelineItem | null>(null);
  const isMobile = useIsMobile();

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

  // Phase 7.39 — derive the legend from the actual event types in the
  // visible set so we don't advertise colors the user isn't seeing.
  const seenTypes = Array.from(
    new Set(visible.map((c) => String(c.type || "other").toLowerCase())),
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Catalyst timeline" hint={`Next ${daysSpan} days · hover a dot for details`} />
      <div
        style={{
          padding: isMobile ? "10px 6px" : "14px 8px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          // No horizontal scroll — the SVG below scales to container
          // width via viewBox + preserveAspectRatio (was overflowX:auto,
          // which let any layout glitch leak as a scrollbar).
          overflow: "hidden",
        }}
      >
        {/* Phase 7.39 — legend so users know what each color means.
            Only types actually present in the current 180-day window
            are shown; no trivia swatches. */}
        {seenTypes.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: isMobile ? 8 : 12, padding: "0 8px 10px", fontSize: "0.7rem", color: "var(--muted)" }}>
            {seenTypes.map((t) => (
              <span key={t} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                <span
                  aria-hidden="true"
                  style={{
                    display: "inline-block",
                    width: 8,
                    height: 8,
                    borderRadius: 4,
                    background: TYPE_COLOR[t] || "#9ca3af",
                  }}
                />
                {typeLabel(t)}
              </span>
            ))}
          </div>
        )}
        <svg
          width="100%"
          height="auto"
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          preserveAspectRatio="xMidYMid meet"
          // 2026-05-18 — was capped at maxWidth: WIDTH (780). Drop the
          // cap so the SVG fills its container at any width; the viewBox
          // + preserveAspectRatio handle proportional scaling. On a
          // 343px mobile container the SVG renders at 343×62 — short
          // but readable for the rail + dots + labels.
          style={{ display: "block", maxWidth: "100%" }}
        >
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

          {/* Catalyst dots
              Phase 7.39 — add a native SVG <title> tooltip that names
              the event, its type, and the exact date so hovering any
              dot reveals "Q3 2026 earnings · Earnings · Aug 5, 2026
              (6 days away)" rather than leaving users staring at an
              unlabelled circle. The visible text above the dot now
              leads with the event type (e.g. "Earnings · 6d") so the
              timeline is self-explanatory without hover. */}
          {visible.map((c, i) => {
            const x = dayToX(c.days_out as number);
            const typeKey = String(c.type || "other").toLowerCase();
            const color = TYPE_COLOR[typeKey] || "#9ca3af";
            const tLabel = typeLabel(c.type);
            const r =
              c.thesis_relevance === "high"
                ? 9
                : c.thesis_relevance === "low"
                ? 5
                : 7;
            const isActive = expanded?.date === c.date && expanded?.title === c.title;
            const title = c.title || tLabel;
            const dateStr = formatDate(c.date);
            const daysPhrase = typeof c.days_out === "number"
              ? ` (${c.days_out} day${c.days_out === 1 ? "" : "s"} away)`
              : "";
            const tooltipText = `${title} · ${tLabel}${dateStr ? " · " + dateStr : ""}${daysPhrase}. Click for details.`;
            return (
              <g key={i} style={{ cursor: "pointer" }} onClick={() => setExpanded(isActive ? null : c)}>
                <title>{tooltipText}</title>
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
                  y={RAIL_Y - r - 20}
                  textAnchor="middle"
                  fontSize={9}
                  fill={color}
                  fontWeight={700}
                  style={{ textTransform: "uppercase", letterSpacing: "0.04em" }}
                >
                  {tLabel}
                </text>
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
