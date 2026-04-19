"use client";

/**
 * ManagementCredibility — management beat/miss track record.
 *
 * Left: reliability score as horizontal bar w/ HIGH/MEDIUM/LOW band label
 * Right: last 4 quarters as colored dots (beat/met/miss)
 */

import React from "react";
import type { GuidanceTrackRecord } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";

export type ManagementCredibilityProps = {
  record?: GuidanceTrackRecord | null;
};

export function ManagementCredibility({ record }: ManagementCredibilityProps) {
  if (!record || record.guidance_credibility_band === "INSUFFICIENT") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Management credibility" />
        <EmptyState
          label={
            !record
              ? "Loading beat/miss history…"
              : "Insufficient guidance history for this symbol."
          }
        />
      </div>
    );
  }

  const band = record.guidance_credibility_band;
  const bandColor =
    band === "HIGH"
      ? "var(--tone-good, #4ade80)"
      : band === "MEDIUM"
      ? "var(--tone-warn, #fbbf24)"
      : "var(--tone-bad, #f87171)";
  const score = record.reliability_score ?? 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Management credibility" hint="Beat / met / miss track record" />
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 20,
          alignItems: "center",
        }}
      >
        {/* Left: reliability bar */}
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div>
            <div
              style={{
                fontSize: "0.58rem",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                color: "var(--muted)",
                fontWeight: 700,
                marginBottom: 4,
              }}
            >
              Reliability
            </div>
            <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
              <div
                style={{
                  fontSize: "1.6rem",
                  fontWeight: 700,
                  color: bandColor,
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {(score * 100).toFixed(0)}%
              </div>
              <span
                style={{
                  fontSize: "0.64rem",
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: `color-mix(in srgb, ${bandColor} 18%, transparent)`,
                  color: bandColor,
                  fontWeight: 700,
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                }}
              >
                {band}
              </span>
            </div>
          </div>

          <div
            style={{
              height: 6,
              background: "var(--border, rgba(255,255,255,0.1))",
              borderRadius: 3,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                height: "100%",
                width: `${Math.min(100, score * 100)}%`,
                background: bandColor,
                borderRadius: 3,
              }}
            />
          </div>

          {record.recent_streak && (
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.4 }}>
              {record.recent_streak}
            </div>
          )}
        </div>

        {/* Right: beat/met/miss tally */}
        <div>
          <div
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              color: "var(--muted)",
              fontWeight: 700,
              marginBottom: 6,
            }}
          >
            Last {record.quarters_evaluated} quarters
          </div>
          <div style={{ display: "flex", gap: 12 }}>
            <Stat label="Beats" n={record.n_beat} color="var(--tone-good)" />
            <Stat label="Met" n={record.n_met} color="var(--tone-warn)" />
            <Stat label="Misses" n={record.n_miss} color="var(--tone-bad)" />
          </div>
          {record.data_source && record.data_source !== "none" && (
            <div style={{ fontSize: "0.6rem", color: "var(--muted)", marginTop: 8, fontStyle: "italic" }}>
              Source: {record.data_source.replace(/_/g, " ")}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Stat({ label, n, color }: { label: string; n: number; color: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 60 }}>
      <div
        style={{
          fontSize: "1.2rem",
          fontWeight: 700,
          color,
          fontVariantNumeric: "tabular-nums",
          lineHeight: 1,
        }}
      >
        {n}
      </div>
      <div
        style={{
          fontSize: "0.6rem",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
    </div>
  );
}
