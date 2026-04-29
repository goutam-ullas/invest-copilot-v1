"use client";

/**
 * RisksTab (now "Risks & opportunities") — Phase 7 PR3 + Phase N1 + Phase N1b.
 *
 * Phase N1 restructure: above the existing filing-extracted heatmaps,
 * surface the Lead Analyst's authored downside reasoning that previously
 * lived only on the Thesis tab — `primary_risk` (the single most-likely
 * break) and `caveats[]` (headwinds the DCF couldn't price).
 *
 * Phase N1b — surface the symmetric upside content too: the LA's
 * `modeling_frame.key_opportunities_to_model[]`. The tab already renders
 * filing-extracted opportunities (Item 7 MD&A) so it has always been
 * dual-purpose; the rename + the LA-authored OpportunitiesToWatch block
 * make that explicit.
 *
 * Triggers lazyLoad("filing_risks") and lazyLoad("filing_opportunities")
 * on mount. Renders graceful empty states when data sparse.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { RiskHeatmap } from "../risks/RiskHeatmap";
import { PrimaryRiskCallout } from "../risks/PrimaryRiskCallout";
import { RisksToWatch } from "../thesis/RisksToWatch";
import { OpportunitiesToWatch } from "../risks/OpportunitiesToWatch";

export type RisksTabProps = {
  /** Phase N1 — full data payload so we can read primary_risk + caveats. */
  data?: any;
  filingRisks: any | null;
  filingOpportunities: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function RisksTab({ data, filingRisks, filingOpportunities, lazyLoad }: RisksTabProps) {
  useEffect(() => {
    lazyLoad("filing_risks");
    lazyLoad("filing_opportunities");
  }, [lazyLoad]);

  // LA-authored downside + upside content (Phase 7.2 + 7.5).
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  // Mirror ThesisTab's resolution path: prefer adversarial-adjusted, fall
  // back to checklist root.
  const adj = ck?.adversarial_adjusted || null;
  const primaryRisk: string | null = adj?.primary_risk || ck?.primary_risk || null;
  const caveats = Array.isArray(ck?.caveats) ? ck.caveats : null;
  // Phase N1b — LA-authored upside levers from modeling_frame.
  const keyOpportunities = Array.isArray(ck?.modeling_frame?.key_opportunities_to_model)
    ? ck.modeling_frame.key_opportunities_to_model
    : null;
  const hasLaDownside = Boolean(
    (typeof primaryRisk === "string" && primaryRisk.trim().length > 0) ||
    (caveats && caveats.length > 0),
  );
  const hasLaUpside = Boolean(keyOpportunities && keyOpportunities.length > 0);
  const hasLaContent = hasLaDownside || hasLaUpside;

  const riskItems = filingRisks?.items || [];
  const oppItems = filingOpportunities?.items || [];
  const hasFilingContent = riskItems.length > 0 || oppItems.length > 0;

  // Loading: still waiting on the filing endpoints AND no LA content yet.
  if (!filingRisks && !filingOpportunities && !hasLaContent) {
    return (
      <div
        style={{
          padding: "40px 24px",
          textAlign: "center",
          color: "var(--muted)",
          fontSize: "0.85rem",
        }}
      >
        Loading risks &amp; opportunities…
      </div>
    );
  }

  // Empty: neither LA content nor filing content. Show the existing
  // explainer (now mentioning both possible reasons for emptiness).
  if (!hasLaContent && !hasFilingContent) {
    return (
      <div
        style={{
          padding: "40px 24px",
          textAlign: "center",
          color: "var(--muted)",
          fontSize: "0.85rem",
          maxWidth: 540,
          margin: "20px auto",
          border: "1px dashed var(--border, rgba(255,255,255,0.1))",
          borderRadius: 10,
          lineHeight: 1.6,
        }}
      >
        <div style={{ color: "var(--text)", fontWeight: 600, marginBottom: 8 }}>
          No structured risks or opportunities for this symbol yet
        </div>
        Extraction runs weekly (Sun 03:30 / 03:40 UTC). Lead Analyst's
        per-symbol risks + opportunities surface on a fresh analysis run;
        filing-extracted landscape populates after the next scheduled scan.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* ─── Lead Analyst authored — downside then upside ─────── */}
      {hasLaContent && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <PrimaryRiskCallout primaryRisk={primaryRisk} />
          <RisksToWatch caveats={caveats} />
          <OpportunitiesToWatch opportunities={keyOpportunities} />
        </div>
      )}

      {/* ─── Section divider ──────────────────────────────────── */}
      {hasLaContent && hasFilingContent && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            color: "var(--muted)",
            fontSize: "0.62rem",
            fontWeight: 700,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            paddingTop: 4,
          }}
        >
          <div
            style={{
              flex: 1,
              height: 1,
              background: "var(--border, rgba(255,255,255,0.08))",
            }}
          />
          <span>
            Filing-extracted landscape · 10-K Item 1A risks &amp; Item 7 opportunities
          </span>
          <div
            style={{
              flex: 1,
              height: 1,
              background: "var(--border, rgba(255,255,255,0.08))",
            }}
          />
        </div>
      )}

      {/* ─── Filing-extracted heatmaps (existing) ─────────────── */}
      {hasFilingContent && (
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
