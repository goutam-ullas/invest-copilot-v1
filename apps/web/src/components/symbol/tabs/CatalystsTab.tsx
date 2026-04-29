"use client";

/**
 * CatalystsTab — Phase 7 PR3. Composes CatalystTimeline +
 * ManagementCredibility + GuidanceTrajectoryChart + TranscriptSignalsPanel.
 *
 * Phase I5 (V3 import) — adds a 3-card "next 90 days" summary row at the
 * top, surfacing the soonest material catalysts at a glance: big mono
 * days-until + title + date + impact tag (HIGH/MED/LOW). The full
 * timeline + management credibility + guidance + transcripts all stay
 * below, unchanged. Additive only — no removals.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { CatalystTimeline, type CatalystTimelineItem } from "../catalysts/CatalystTimeline";
import { ManagementCredibility } from "../catalysts/ManagementCredibility";
import { GuidanceTrajectoryChart } from "../catalysts/GuidanceTrajectoryChart";
import { TranscriptSignalsPanel } from "../catalysts/TranscriptSignalsPanel";

export type CatalystsTabProps = {
  catalystsPlus: any | null;
  guidanceTrackRecord: any | null;
  guidanceTrajectory: any | null;
  transcriptSignals: any | null;
  lazyLoad: (section: LazySection) => void;
};

const IMPACT_COLOR: Record<string, string> = {
  high: "var(--tone-bad, #f87171)",
  medium: "var(--tone-warn, #fbbf24)",
  low: "var(--muted, #9ca3af)",
};
const IMPACT_LABEL: Record<string, string> = {
  high: "HIGH",
  medium: "MED",
  low: "LOW",
};

function formatDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(String(iso).slice(0, 10));
    if (Number.isNaN(d.getTime())) return null;
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  } catch {
    return null;
  }
}

function UpcomingCatalystCards({ items }: { items: CatalystTimelineItem[] }) {
  // Filter to ≤90 days out, sort ascending, take top 3.
  const upcoming = (items || [])
    .filter((c) => typeof c.days_out === "number" && c.days_out! >= 0 && c.days_out! <= 90)
    .sort((a, b) => (a.days_out || 0) - (b.days_out || 0))
    .slice(0, 3);

  if (upcoming.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div
        style={{
          fontSize: "0.66rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        Next 90 days · soonest material catalysts
      </div>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: 10,
        }}
      >
        {upcoming.map((c, i) => {
          const impactKey = String(c.thesis_relevance || "low").toLowerCase();
          const impactColor = IMPACT_COLOR[impactKey] || IMPACT_COLOR.low;
          const impactLabel = IMPACT_LABEL[impactKey] || "LOW";
          const dateStr = formatDate(c.date);
          const days = c.days_out ?? 0;
          return (
            <div
              key={i}
              style={{
                padding: "14px 16px",
                background: "var(--card, #16181c)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 10,
                display: "flex",
                gap: 14,
                alignItems: "flex-start",
              }}
            >
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  flexShrink: 0,
                  minWidth: 52,
                }}
              >
                <div
                  style={{
                    fontSize: "1.6rem",
                    fontWeight: 700,
                    color: impactColor,
                    fontFamily: "var(--mono, ui-monospace, monospace)",
                    lineHeight: 1,
                  }}
                >
                  {days}
                </div>
                <div
                  style={{
                    fontSize: "0.58rem",
                    color: "var(--muted)",
                    textTransform: "uppercase",
                    letterSpacing: "0.06em",
                    marginTop: 2,
                    fontWeight: 600,
                  }}
                >
                  {days === 1 ? "day" : "days"}
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 4, flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    fontSize: "0.82rem",
                    fontWeight: 700,
                    color: "var(--text)",
                    lineHeight: 1.3,
                    overflow: "hidden",
                    display: "-webkit-box",
                    WebkitLineClamp: 2,
                    WebkitBoxOrient: "vertical",
                  }}
                >
                  {c.title || "Catalyst"}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  {dateStr && (
                    <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
                      {dateStr}
                    </span>
                  )}
                  <span
                    style={{
                      fontSize: "0.6rem",
                      fontWeight: 700,
                      letterSpacing: "0.08em",
                      color: impactColor,
                      padding: "2px 6px",
                      borderRadius: 4,
                      background: `${impactColor}1a`,
                      border: `1px solid ${impactColor}40`,
                    }}
                  >
                    {impactLabel}
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function CatalystsTab({
  catalystsPlus,
  guidanceTrackRecord,
  guidanceTrajectory,
  transcriptSignals,
  lazyLoad,
}: CatalystsTabProps) {
  useEffect(() => {
    lazyLoad("catalysts_plus");
    lazyLoad("guidance_track_record");
    lazyLoad("guidance_trajectory");
    lazyLoad("transcript_signals");
  }, [lazyLoad]);

  const items: CatalystTimelineItem[] = catalystsPlus?.items || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24, padding: "16px 0 32px" }}>
      <UpcomingCatalystCards items={items} />
      <CatalystTimeline items={items} />
      <ManagementCredibility record={guidanceTrackRecord?.record} />
      <GuidanceTrajectoryChart
        trajectory={guidanceTrajectory?.trajectory}
        latestTranscript={transcriptSignals?.signals}
      />
      <TranscriptSignalsPanel signals={transcriptSignals?.signals} />
    </div>
  );
}
