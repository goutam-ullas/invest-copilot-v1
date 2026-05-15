"use client";

/**
 * PrimaryRiskCallout — Phase N1.
 *
 * Single tone-bad inset block surfacing the Lead Analyst's authored
 * `primary_risk` field — the single most-likely "what would break this
 * thesis" the LA flagged. Previously rendered only on the Thesis tab
 * (BullBearEvidence empty-state + ViewConditions bear path); now also
 * surfaced at the top of the Risks tab, where users naturally come
 * looking for "what could go wrong."
 *
 * Renders nothing when `primaryRisk` is null/empty (legacy rows).
 */

import React from "react";
import { RichText } from "@/components/shared/RichText";

export type PrimaryRiskCalloutProps = {
  primaryRisk?: string | null;
};

export function PrimaryRiskCallout({ primaryRisk }: PrimaryRiskCalloutProps) {
  const text = typeof primaryRisk === "string" ? primaryRisk.trim() : "";
  if (!text) return null;

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "rgba(248, 113, 113, 0.08)",
        border: "1px solid rgba(248, 113, 113, 0.25)",
        borderLeft: "3px solid var(--tone-bad, #f87171)",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--tone-bad, #f87171)",
          display: "flex",
          alignItems: "center",
          gap: 6,
        }}
      >
        <span aria-hidden>⚠</span>
        Primary risk
      </div>
      <div style={{ fontSize: "0.86rem", color: "var(--text)", lineHeight: 1.55 }}>
        <RichText text={text} />
      </div>
      <div
        style={{
          fontSize: "0.66rem",
          color: "var(--muted)",
          fontStyle: "italic",
          opacity: 0.85,
          marginTop: 2,
        }}
      >
        The single most-likely break the Lead Analyst flagged. The caveats
        and filing-extracted risks below add color around this central call.
      </div>
    </div>
  );
}
