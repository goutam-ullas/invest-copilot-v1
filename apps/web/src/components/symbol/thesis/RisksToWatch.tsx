"use client";

/**
 * RisksToWatch — Phase 7.2
 *
 * Renders `ck.caveats[]` — the headwinds the Lead Analyst identified that
 * could NOT be priced into the DCF (momentum, consensus revision, binary
 * regulatory outcomes, governance qualms). These were previously the
 * vote-override triggers that flipped the view against the DCF direction;
 * the new contract bars that, so they surface here as explicit caveats.
 *
 * They inform conviction calibration but do not flip the sign of the
 * published verdict.
 *
 * Graceful: when `caveats` is empty or undefined the component renders
 * nothing (legacy rows, or symbols where the DCF captures all headwinds
 * adequately).
 */

import React from "react";
import type { Caveat } from "@/lib/symbolTypes";
import { RichText } from "@/components/shared/RichText";

export type RisksToWatchProps = {
  caveats?: Caveat[] | null;
};

const SEVERITY_ORDER: Record<string, number> = { HIGH: 0, MEDIUM: 1, LOW: 2 };

function severityColor(severity: string): string {
  const s = String(severity || "").toUpperCase();
  if (s === "HIGH") return "var(--tone-bad, #f87171)";
  if (s === "MEDIUM") return "var(--tone-warn, #fbbf24)";
  return "var(--muted, #9ca3af)";
}

/**
 * Phase 7.7f — "Track via:" hint derived from the caveat's category.
 * The Caveat type doesn't carry an explicit tracking suggestion; these
 * map each canonical category to a concrete data source the reader can
 * monitor. Gives the risks panel a prescriptive "how do I update my
 * conviction on this" instead of leaving it declarative-only.
 */
const TRACK_VIA_BY_CATEGORY: Record<string, string> = {
  momentum: "Weekly technical signals + price vs 50/200-day moving averages",
  consensus_revision: "Next-quarter estimate revision breadth on Finnhub / Bloomberg",
  governance: "Proxy filings, 8-K management changes, insider-transaction sentiment",
  binary_regulatory: "Court docket, regulatory calendar, agency hearing dates",
  regulatory: "Next regulatory decision window + jurisdiction-specific case filings",
  technology_risk: "Competitor product launches, peer margin commentary in earnings",
  "technology risk": "Competitor product launches, peer margin commentary in earnings",
  macro: "Fed rate path, inflation prints, currency moves in exposed geographies",
  execution: "Management Q&A hedging tone on next earnings call",
  competitive: "Peer share filings + pricing data points in trade press",
  customer_concentration: "Top-10-customer disclosures in the next 10-Q",
  litigation: "Court docket; material-developments sections of next 10-Q",
  supply_chain: "Inventory-days trend + component lead-time disclosures",
};

function trackViaForCategory(category?: string | null): string | null {
  if (!category) return null;
  const key = category.toLowerCase().replace(/\s+/g, "_");
  return (
    TRACK_VIA_BY_CATEGORY[key] ??
    TRACK_VIA_BY_CATEGORY[category.toLowerCase()] ??
    null
  );
}

function severityBg(severity: string): string {
  const s = String(severity || "").toUpperCase();
  if (s === "HIGH") return "rgba(248,113,113,0.1)";
  if (s === "MEDIUM") return "rgba(251,191,36,0.1)";
  return "rgba(255,255,255,0.04)";
}

export function RisksToWatch({ caveats }: RisksToWatchProps) {
  if (!Array.isArray(caveats) || caveats.length === 0) return null;

  // Sort by severity descending so HIGH items surface first.
  const sorted = [...caveats].sort(
    (a, b) =>
      (SEVERITY_ORDER[String(a.severity).toUpperCase()] ?? 3) -
      (SEVERITY_ORDER[String(b.severity).toUpperCase()] ?? 3),
  );

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 10,
        padding: "14px 16px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          Risks to watch
        </div>
        <div
          style={{
            fontSize: "0.62rem",
            color: "var(--muted)",
            fontStyle: "italic",
          }}
          title="These headwinds could not be fully priced into Dawo's valuation scenarios — they lower conviction but do not flip the view."
        >
          {sorted.length} flagged · caveats, not vetoes
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {sorted.map((caveat, idx) => (
          <CaveatRow key={idx} caveat={caveat} />
        ))}
      </div>
    </div>
  );
}

function CaveatRow({ caveat }: { caveat: Caveat }) {
  const sev = String(caveat.severity || "").toUpperCase();
  const trackVia = trackViaForCategory(caveat.category);
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        padding: "8px 10px",
        background: severityBg(sev),
        borderRadius: 8,
        border: `1px solid ${severityColor(sev)}33`,
      }}
    >
      {/* Severity chip */}
      <span
        style={{
          flexShrink: 0,
          fontSize: "0.56rem",
          fontWeight: 700,
          color: severityColor(sev),
          background: "var(--bg, #0a0b0d)",
          border: `1px solid ${severityColor(sev)}`,
          padding: "2px 7px",
          borderRadius: 4,
          letterSpacing: "0.06em",
          marginTop: 2,
        }}
      >
        {sev || "—"}
      </span>

      <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0, flex: 1 }}>
        <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.5 }}>
          <RichText text={caveat.description} />
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", fontSize: "0.66rem" }}>
          {caveat.category && (
            <span style={{ color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600 }}>
              {caveat.category.replace(/_/g, " ")}
            </span>
          )}
          {caveat.signal_source && (
            <span style={{ color: "var(--muted)" }}>
              source: {caveat.signal_source}
            </span>
          )}
        </div>
        {trackVia && (
          <div
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              lineHeight: 1.4,
              paddingTop: 3,
              borderTop: "1px dashed var(--border, rgba(255,255,255,0.08))",
              marginTop: 3,
              display: "flex",
              gap: 6,
            }}
          >
            <span
              style={{
                color: "var(--muted)",
                fontWeight: 700,
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                fontSize: "0.6rem",
                flexShrink: 0,
                paddingTop: 1,
              }}
            >
              Track via:
            </span>
            <span style={{ color: "var(--text)" }}>{trackVia}</span>
          </div>
        )}
      </div>
    </div>
  );
}
