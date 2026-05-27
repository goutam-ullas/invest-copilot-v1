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
import { Card } from "../system/Card";
import { TYPE, SPACE, tone } from "../system/tokens";

export type PrimaryRiskCalloutProps = {
  primaryRisk?: string | null;
};

export function PrimaryRiskCallout({ primaryRisk }: PrimaryRiskCalloutProps) {
  const text = typeof primaryRisk === "string" ? primaryRisk.trim() : "";
  if (!text) return null;

  return (
    <Card accent="bad" tint="bad" gap={SPACE.sm}>
      <div style={{ ...TYPE.microLabel, color: tone("bad"), display: "flex", alignItems: "center", gap: 6 }}>
        <span aria-hidden>⚠</span>
        Primary risk
      </div>
      <div style={TYPE.body}>
        <RichText text={text} />
      </div>
      <div style={{ ...TYPE.caption, fontStyle: "italic" }}>
        The single most-likely break the Lead Analyst flagged.
      </div>
    </Card>
  );
}
