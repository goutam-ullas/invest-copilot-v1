"use client";

/**
 * RisksTab — Phase 7 PR3. Composes Risk heatmap + Opportunity heatmap.
 *
 * Triggers lazyLoad("filing_risks") and lazyLoad("filing_opportunities")
 * on mount. Renders an empty state with a call to the 10-K backfill
 * when both endpoints return no items.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { RiskHeatmap } from "../risks/RiskHeatmap";

export type RisksTabProps = {
  filingRisks: any | null;
  filingOpportunities: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function RisksTab({ filingRisks, filingOpportunities, lazyLoad }: RisksTabProps) {
  useEffect(() => {
    lazyLoad("filing_risks");
    lazyLoad("filing_opportunities");
  }, [lazyLoad]);

  const riskItems = filingRisks?.items || [];
  const oppItems = filingOpportunities?.items || [];
  const hasAny = riskItems.length > 0 || oppItems.length > 0;

  if (!filingRisks && !filingOpportunities) {
    // Both still loading
    return (
      <div
        style={{
          padding: "40px 24px",
          textAlign: "center",
          color: "var(--muted)",
          fontSize: "0.85rem",
        }}
      >
        Loading risk and opportunity landscape…
      </div>
    );
  }

  if (!hasAny) {
    return (
      <div
        style={{
          padding: "40px 24px",
          textAlign: "center",
          color: "var(--muted)",
          fontSize: "0.85rem",
          maxWidth: 500,
          margin: "20px auto",
          border: "1px dashed var(--border, rgba(255,255,255,0.1))",
          borderRadius: 10,
          lineHeight: 1.6,
        }}
      >
        <div style={{ color: "var(--text)", fontWeight: 600, marginBottom: 8 }}>
          No structured risks or opportunities for this symbol yet
        </div>
        The Item 1A and Item 7 MD&amp;A extraction engines run weekly
        (Sunday 03:30 / 03:40 UTC). Newly covered symbols populate
        after the next scheduled run.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 28, padding: "16px 0 32px" }}>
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
  );
}
