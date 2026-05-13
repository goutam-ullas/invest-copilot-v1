"use client";

/**
 * GuidanceTrajectoryChart — 4-quarter forward_guidance.revenue_direction
 * pattern, rendered as arrow-bars + pattern badge + key guidance quote.
 */

import React from "react";
import type { GuidanceTrajectory, TranscriptSignals } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";

export type GuidanceTrajectoryChartProps = {
  trajectory?: GuidanceTrajectory | null;
  latestTranscript?: TranscriptSignals | null;
};

const PATTERN_COPY: Record<string, { label: string; color: string; desc: string }> = {
  durable_raise: {
    label: "Durable raise",
    color: "var(--tone-good, #4ade80)",
    desc:
      "Multi-quarter raised-guidance streak — management is consistently delivering upside, +50bps additive to base growth per researcher rule.",
  },
  durable_cut: {
    label: "Durable cut",
    color: "var(--tone-bad, #f87171)",
    desc:
      "Multi-quarter lowered-guidance streak — structural weakness signal, −50bps additive to base growth per researcher rule.",
  },
  mixed: {
    label: "Mixed",
    color: "var(--tone-warn, #fbbf24)",
    desc: "Directional signals cancel; per-quarter rule alone applies.",
  },
  insufficient: {
    label: "Insufficient",
    color: "var(--muted, #9ca3af)",
    desc: "Fewer than 2 usable quarters — trajectory rule does not fire.",
  },
};

export function GuidanceTrajectoryChart({
  trajectory,
  latestTranscript,
}: GuidanceTrajectoryChartProps) {
  const isMobile = useIsMobile();
  if (!trajectory) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Guidance trajectory" />
        <EmptyState label="Loading 4-quarter guidance history…" />
      </div>
    );
  }

  const copy = PATTERN_COPY[trajectory.pattern] || PATTERN_COPY.insufficient;
  const keyQuote = latestTranscript?.forward_guidance?.key_guidance_quote;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Guidance trajectory"
        hint={`${trajectory.n_quarters} quarters of management guidance direction`}
      />
      <div
        style={{
          padding: isMobile ? "12px 10px" : "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 12,
        }}
      >
        {/* Pattern badge + description */}
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span
            style={{
              fontSize: "0.68rem",
              padding: "3px 10px",
              borderRadius: 999,
              background: `color-mix(in srgb, ${copy.color} 18%, transparent)`,
              color: copy.color,
              fontWeight: 700,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
            }}
          >
            {copy.label}
          </span>
          <span style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.4 }}>
            {copy.desc}
          </span>
        </div>

        {/* 4-quarter bars, most recent on the right */}
        {trajectory.directions.length > 0 && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: `repeat(${trajectory.directions.length}, 1fr)`,
              gap: 6,
              height: 80,
              alignItems: "end",
            }}
          >
            {[...trajectory.directions].reverse().map((d, i, arr) => (
              <DirectionBar key={i} direction={d} quarterIdx={arr.length - i} latest={i === arr.length - 1} />
            ))}
          </div>
        )}

        {/* Row labels */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: `repeat(${Math.max(trajectory.directions.length, 1)}, 1fr)`,
            gap: 6,
            fontSize: "0.6rem",
            color: "var(--muted)",
            textAlign: "center",
          }}
        >
          {[...trajectory.directions].reverse().map((_, i, arr) => (
            <span key={i}>
              {i === arr.length - 1 ? "Latest" : `Q-${arr.length - i - 1}`}
            </span>
          ))}
        </div>

        {/* Latest key guidance quote */}
        {keyQuote && (
          <div
            style={{
              marginTop: 4,
              padding: "10px 12px",
              background: "var(--card2, #1a1c20)",
              borderLeft: "3px solid var(--accent, #1A8FD4)",
              borderRadius: 6,
              fontSize: "0.78rem",
              color: "var(--text)",
              lineHeight: 1.5,
              fontStyle: "italic",
            }}
          >
            “{keyQuote}”
          </div>
        )}
      </div>
    </div>
  );
}

function DirectionBar({
  direction,
  quarterIdx,
  latest,
}: {
  direction: string;
  quarterIdx: number;
  latest: boolean;
}) {
  const color =
    direction === "raised"
      ? "var(--tone-good, #4ade80)"
      : direction === "lowered"
      ? "var(--tone-bad, #f87171)"
      : "var(--tone-warn, #fbbf24)";
  const height = direction === "raised" || direction === "lowered" ? 60 : 28;
  const arrow = direction === "raised" ? "↑" : direction === "lowered" ? "↓" : "→";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        height: "100%",
        justifyContent: "flex-end",
      }}
    >
      <span style={{ fontSize: "1rem", fontWeight: 700, color, marginBottom: 4 }}>
        {arrow}
      </span>
      <div
        style={{
          height,
          width: "60%",
          minWidth: 20,
          maxWidth: 36,
          background: color,
          opacity: latest ? 1 : 0.55,
          borderRadius: 4,
        }}
        title={direction}
      />
    </div>
  );
}
