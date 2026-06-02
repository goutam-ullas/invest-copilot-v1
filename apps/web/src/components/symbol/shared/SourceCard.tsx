"use client";

/**
 * SourceCard — Evidence Ledger v2 rich source card.
 *
 * Replaces the bare label "pills" under the three Sources buckets. Each card
 * shows what the reader needs to TRUST a claim:
 *   • the source name + provenance label + as-of date
 *   • the VERBATIM excerpt (news / filing / transcript) OR the concrete
 *     datapoint (consensus PT, forensic score, insider flow…)
 *   • an "Open source →" deep link when one exists
 *
 * Used by SourcesIndependencePanel (the bucketed rail) and by CitedProse's
 * inline-citation popover. Degrades gracefully when excerpt + datapoint are
 * both absent (renders just the name + link).
 */

import React from "react";
import type { EvidenceItem } from "@/lib/symbolTypes";
import { TYPE, RADIUS, SPACE, SURFACE, tone } from "../system/tokens";
import { stripHtml } from "@/lib/sanitize";

const PROV_COLOR: Record<string, string> = {
  independent: tone("good"),
  market_derived: "var(--accent-text, #1A8FD4)",
  market: "var(--accent-text, #1A8FD4)",
  self_reported: tone("caution"),
  company: tone("caution"),
  derived: "var(--muted, #9ca3af)",
  model: "var(--muted, #9ca3af)",
};

function provColor(item: EvidenceItem): string {
  const k = (item.provenance_class || item.bucket || "").toLowerCase();
  return PROV_COLOR[k] || "var(--muted)";
}

function formatDatapoint(dp: EvidenceItem["datapoint"]): string {
  if (!dp) return "";
  const unit = dp.unit || "";
  let v = dp.value;
  if (typeof v === "number") {
    // $ before the number; everything else trails.
    if (unit === "$") return `$${v.toLocaleString()}`;
    return `${v.toLocaleString()}${unit}`;
  }
  return `${v ?? ""}${unit && typeof v !== "string" ? unit : ""}`.trim();
}

export function SourceCard({
  item,
  compact = false,
}: {
  item: EvidenceItem;
  /** Tighter padding for dense rails. */
  compact?: boolean;
}) {
  const accent = provColor(item);
  const dpText = item.datapoint ? formatDatapoint(item.datapoint) : "";
  const meta = [item.provenance_label, item.as_of ? `as of ${item.as_of}` : ""]
    .filter(Boolean)
    .join(" · ");

  return (
    <div
      style={{
        border: `1px solid ${SURFACE.border}`,
        borderLeft: `3px solid ${accent}`,
        borderRadius: RADIUS.inner,
        background: SURFACE.card2,
        padding: compact ? "8px 10px" : "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 5,
      }}
    >
      {/* Header: source name + numbered chip + meta */}
      <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
        {typeof item.id === "number" && (
          <span
            aria-hidden
            style={{
              ...TYPE.microLabel,
              color: accent,
              border: `1px solid ${accent}`,
              borderRadius: RADIUS.pill,
              padding: "0 5px",
              lineHeight: 1.5,
            }}
          >
            {item.id}
          </span>
        )}
        <span style={{ ...TYPE.bodyStrong, fontSize: "0.8rem", overflowWrap: "anywhere", minWidth: 0 }}>{stripHtml(item.source_name)}</span>
        {meta && <span style={TYPE.caption}>{meta}</span>}
      </div>

      {/* The substance: verbatim excerpt OR concrete datapoint. */}
      {item.excerpt ? (
        <div
          style={{
            ...TYPE.body,
            fontSize: "0.8rem",
            color: "var(--text)",
            borderLeft: `2px solid ${SURFACE.border}`,
            paddingLeft: 8,
            fontStyle: "italic",
            overflowWrap: "anywhere",
          }}
        >
          “{stripHtml(item.excerpt)}”
        </div>
      ) : item.datapoint ? (
        <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
          <span style={{ ...TYPE.bodyStrong, ...TYPE.numeric, color: accent, fontSize: "0.9rem" }}>
            {dpText}
          </span>
          <span style={TYPE.caption}>{item.datapoint.label}</span>
        </div>
      ) : null}

      {/* Deep link */}
      {item.source_url && (
        <a
          href={item.source_url}
          target="_blank"
          rel="noopener noreferrer"
          style={{
            ...TYPE.caption,
            color: "var(--accent-text, #1A8FD4)",
            textDecoration: "none",
            display: "inline-flex",
            alignItems: "center",
            gap: 3,
            width: "fit-content",
          }}
        >
          Open source <span aria-hidden>→</span>
        </a>
      )}
    </div>
  );
}

/**
 * SourceBuckets — render the three reader-facing buckets as columns of
 * SourceCards. Used by SourcesIndependencePanel when Evidence Ledger v2 is
 * present. Falls back to nothing (caller handles the legacy path) when empty.
 */
export function SourceBuckets({
  buckets,
}: {
  buckets: { key: string; title: string; blurb?: string; items: EvidenceItem[] }[];
}) {
  if (!buckets?.length) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      {buckets.map((b) => (
        <div key={b.key} style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <div style={TYPE.cardTitle}>{b.title}</div>
            {b.blurb && <div style={TYPE.caption}>{b.blurb}</div>}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
            {b.items.map((it, i) => (
              <SourceCard key={it.id ?? i} item={it} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
