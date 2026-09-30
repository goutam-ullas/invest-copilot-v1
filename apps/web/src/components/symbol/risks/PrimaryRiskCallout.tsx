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
import { CitedProse, type Citation } from "../thesis/CitedProse";
import { Card } from "../system/Card";
import { TYPE, SPACE, tone } from "../system/tokens";
import { TriangleAlert } from "lucide-react";

export type PrimaryRiskCalloutProps = {
  primaryRisk?: string | null;
  /** Narrative citations so [^N] markers in the risk text hover-preview
   *  their source. Optional — falls back to plain text on legacy rows. */
  citations?: Citation[] | null;
  symbol?: string;
};

export function PrimaryRiskCallout({ primaryRisk, citations, symbol }: PrimaryRiskCalloutProps) {
  const text = typeof primaryRisk === "string" ? primaryRisk.trim() : "";
  if (!text) return null;

  const hasCitations = Array.isArray(citations) && citations.length > 0;

  return (
    <Card accent="bad" tint="bad" gap={SPACE.sm}>
      <div style={{ ...TYPE.microLabel, color: tone("bad"), display: "flex", alignItems: "center", gap: 6 }}>
        <TriangleAlert size={14} aria-hidden="true" />
        Primary risk
      </div>
      <div style={TYPE.body}>
        {hasCitations && symbol ? (
          <CitedProse prose={text} citations={citations!} symbol={symbol} hideBibliography />
        ) : (
          <RichText text={text} />
        )}
      </div>
      <div style={{ ...TYPE.caption, fontStyle: "italic" }}>
        The single most-likely break Dawo Research flagged.
      </div>
    </Card>
  );
}
