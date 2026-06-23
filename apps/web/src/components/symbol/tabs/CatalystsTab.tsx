"use client";

/**
 * CatalystsTab — Phase 7 PR3 + Phase N2.
 *
 * Phase N2 restructure: replaces the 3-card summary at the top (Phase I5)
 * — which duplicated the timeline below — with a synthesized
 * `ManagementContextBand` (credibility × trajectory → narrative
 * implication) plus a single prominent "next event" strip. Existing
 * Credibility / Trajectory / TranscriptSignals panels stay below as
 * the detail visuals; transcript signals lists are truncated to keep
 * the panel scannable on rich-data symbols.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { CatalystTimeline, type CatalystTimelineItem } from "../catalysts/CatalystTimeline";
// 2026-05-16 IA redesign — ManagementContextBand / ManagementCredibility /
// GuidanceTrajectoryChart / TranscriptSignalsPanel moved to the new
// Quality tab (#quality). They answer "does management deliver?" which
// belongs with the rest of the business-quality picture, not on the
// catalysts/filings tab. This tab is now purely event-and-disclosure.
// 2026-05-15 IA redesign: filing-extracted Item 1A risks + Item 7 MD&A
// opportunities absorbed from the retired RisksTab. They belong here:
// they're event-anchored disclosures from filings, not the LA's bear
// case (the LA-authored bear case lives on the Scenarios tab's bear
// card now, with its own caveats list).
import { RiskHeatmap } from "../risks/RiskHeatmap";
import { PrimaryRiskCallout } from "../risks/PrimaryRiskCallout";
import { OpportunitiesToWatch } from "../risks/OpportunitiesToWatch";
import { TabSectionDivider } from "./TabSectionDivider";
import { useIsMobile } from "@/lib/useIsMobile";
import { MacroContextBlock } from "../catalysts/MacroContextBlock";

export type CatalystsTabProps = {
  /** 2026-05-15 — passed in so we can read the LA-authored
   *  `key_opportunities_to_model` from `ck.modeling_frame`. */
  data?: any | null;
  catalystsPlus: any | null;
  /** 2026-05-15 — absorbed from RisksTab. */
  filingRisks?: any | null;
  filingOpportunities?: any | null;
  lazyLoad: (section: LazySection) => void;
  /** 2026-06-23 — threaded so the LA primary-risk callout (moved here from
   *  the thesis section to unify the two risk surfaces) can hover-preview
   *  its [^N] citations via CitedProse. */
  symbol?: string | null;
};

const IMPACT_COLOR: Record<string, string> = {
  high: "var(--tone-bad, #f87171)",
  medium: "var(--tone-warn, #fbbf24)",
  low: "var(--muted, #9ca3af)",
};
const IMPACT_LABEL: Record<string, string> = {
  high: "HIGH IMPACT",
  medium: "MED IMPACT",
  low: "LOW IMPACT",
};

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

/**
 * Phase N2 — single prominent strip showing the most-imminent high-impact
 * catalyst. Replaces the 3-card "next 90 days" panel (which duplicated the
 * timeline). When no high-impact item exists in window, falls back to the
 * soonest medium-impact event; renders nothing if both are absent.
 */
function NextEventStrip({ items, isMobile }: { items: CatalystTimelineItem[]; isMobile?: boolean }) {
  const inWindow = (items || []).filter(
    (c) => typeof c.days_out === "number" && c.days_out! >= 0 && c.days_out! <= 90,
  );
  if (inWindow.length === 0) return null;
  const sorted = [...inWindow].sort((a, b) => (a.days_out || 0) - (b.days_out || 0));
  // Prefer high-impact; else medium; else first (low).
  const next =
    sorted.find((c) => String(c.thesis_relevance || "").toLowerCase() === "high") ??
    sorted.find((c) => String(c.thesis_relevance || "").toLowerCase() === "medium") ??
    sorted[0];
  if (!next) return null;
  const impactKey = String(next.thesis_relevance || "low").toLowerCase();
  const impactColor = IMPACT_COLOR[impactKey] || IMPACT_COLOR.low;
  const impactLabel = IMPACT_LABEL[impactKey] || "LOW IMPACT";
  const days = next.days_out ?? 0;
  const dateStr = formatDate(next.date);
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: isMobile ? 12 : 16,
        padding: isMobile ? "10px 12px" : "12px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${impactColor}`,
        borderRadius: 10,
      }}
    >
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          flexShrink: 0,
          minWidth: 56,
        }}
      >
        <div
          className="rd-num"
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
            fontSize: "0.56rem",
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
            fontSize: "0.6rem",
            fontWeight: 700,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          Next concrete event
        </div>
        <div
          style={{
            fontSize: "0.94rem",
            fontWeight: 700,
            color: "var(--text)",
            lineHeight: 1.3,
          }}
        >
          {next.title || "Catalyst"}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {dateStr && (
            <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>{dateStr}</span>
          )}
          <span
            style={{
              fontSize: "0.6rem",
              fontWeight: 800,
              letterSpacing: "0.08em",
              color: impactColor,
              padding: "2px 7px",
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
}

export function CatalystsTab({
  data,
  catalystsPlus,
  filingRisks,
  filingOpportunities,
  lazyLoad,
  symbol,
}: CatalystsTabProps) {
  const isMobile = useIsMobile();
  useEffect(() => {
    lazyLoad("catalysts_plus");
    // 2026-05-15 — absorbed from RisksTab.
    lazyLoad("filing_risks");
    lazyLoad("filing_opportunities");
    // Management-quality lazy loads (guidance_*, transcript_signals)
    // moved to the Quality tab as of 2026-05-16.
  }, [lazyLoad]);

  const items: CatalystTimelineItem[] = catalystsPlus?.items || [];

  const hasUpcoming = items.length > 0;

  // 2026-05-15 IA redesign — filing-extracted risks + opportunities
  // from the retired RisksTab.
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const keyOpportunities = Array.isArray(ck?.modeling_frame?.key_opportunities_to_model)
    ? ck.modeling_frame.key_opportunities_to_model
    : null;
  const riskItems = filingRisks?.items || [];
  const oppItems = filingOpportunities?.items || [];
  const hasFilingFlags = riskItems.length > 0 || oppItems.length > 0;
  const hasOpportunities = Boolean(keyOpportunities && keyOpportunities.length > 0);

  const macroContext = catalystsPlus?.macro_context || null;

  // LA-authored primary risk — moved here (from the thesis section) so the two
  // risk surfaces (the LA's single biggest break + the filing-flagged risks)
  // live together in "What's next" instead of being split across the brief.
  const primaryRisk: string | null =
    data?.debate?.adjudication?.primary_risk || ck?.primary_risk || null;
  const citations = data?.narrative?.citations || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* ─── Macro context ──────────────────────────────────
          2026-05-18 — live macro regime + key indicators + geopolitics
          + sector-specific implication. Hides itself when the
          /catalysts-plus endpoint returns no macro_context payload. */}
      {macroContext && (
        <>
          <TabSectionDivider label="Macro context" />
          <MacroContextBlock macro={macroContext} />
        </>
      )}

      {/* ─── Upcoming catalysts ─────────────────────────────── */}
      {hasUpcoming && <TabSectionDivider label="Upcoming catalysts" />}
      {/* Phase N2 — single most-imminent material catalyst */}
      <NextEventStrip items={items} isMobile={isMobile} />
      <CatalystTimeline items={items} />

      {/* ─── The biggest risk (LA-authored) ─────────────────── */}
      {/* 2026-06-23 — relocated here from the thesis section so risk lives in
          one place: the LA's single biggest break leads, the filing-flagged
          risks below are the supporting detail. */}
      {primaryRisk && (
        <>
          <TabSectionDivider label="The biggest risk" />
          <PrimaryRiskCallout
            primaryRisk={primaryRisk}
            citations={citations}
            symbol={symbol || data?.symbol || undefined}
          />
        </>
      )}

      {/* 2026-05-16 IA redesign — "How reliable is guidance?" +
          "Latest earnings call" sections moved to the Quality tab.
          Guidance track record + trajectory + transcript signals all
          answer "does management deliver?" and belong with the rest
          of the business-quality picture, not on the events tab. */}

      {/* ─── LA-authored opportunities (key_opportunities_to_model) ── */}
      {/* 2026-05-15 — symmetric upside content from the LA's modeling
          frame. Was on the retired RisksTab. The downside symmetry
          (primary_risk + caveats) lives on the Scenarios tab's bear
          card; the upside levers naturally pair with the catalysts
          timeline above. */}
      {hasOpportunities && (
        <>
          <TabSectionDivider label="Opportunities the LA is watching" />
          <OpportunitiesToWatch opportunities={keyOpportunities} />
        </>
      )}

      {/* ─── Filing-extracted heatmaps (Item 1A + Item 7) ───── */}
      {/* 2026-05-15 — absorbed from RisksTab. Filing disclosures are
          event-anchored facts the company itself surfaced — they
          belong on the catalysts/filings tab, not in the LA-authored
          bear case (which lives on the Scenarios tab). */}
      {hasFilingFlags && (
        <TabSectionDivider label="What the filings flag" />
      )}
      {hasFilingFlags && (
        <div style={{ display: "flex", flexDirection: "column", gap: 28 }}>
          <RiskHeatmap
            items={riskItems}
            side="risk"
            disruptionFlag={!!filingRisks?.disruption_flag}
            accessionNo={filingRisks?.accession_no ?? null}
            asOf={filingRisks?.as_of ?? null}
            filingSection="10-K Item 1A"
          />
          <RiskHeatmap
            items={oppItems}
            side="opportunity"
            disruptionFlag={!!filingOpportunities?.disruption_winner}
            accessionNo={filingOpportunities?.accession_no ?? null}
            asOf={filingOpportunities?.as_of ?? null}
            filingSection="10-K Item 7 (MD&A)"
          />
        </div>
      )}
    </div>
  );
}
