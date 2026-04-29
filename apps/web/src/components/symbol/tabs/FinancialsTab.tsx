"use client";

/**
 * FinancialsTab — Phase 7 PR3 + Phase H5.
 * - Forensics 4-card glance (Piotroski / Beneish / Altman / FCF quality)
 * - Segment revenue donut + mix trend
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { SegmentRevenueDonut } from "../financials/SegmentRevenueDonut";
import { SegmentMixTrend } from "../financials/SegmentMixTrend";
import { ForensicsGrid } from "../financials/ForensicsGrid";

export type FinancialsTabProps = {
  segments: any | null;
  forensic?: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function FinancialsTab({ segments, forensic, lazyLoad }: FinancialsTabProps) {
  useEffect(() => {
    lazyLoad("segments");
    // Phase H5 — forensic checks now surface at the top of this tab.
    lazyLoad("forensic");
  }, [lazyLoad]);

  const latest = segments?.latest || [];
  const history = segments?.history || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24, padding: "16px 0 32px" }}>
      <ForensicsGrid forensic={forensic} />
      <SegmentRevenueDonut segments={latest} />
      <SegmentMixTrend history={history} />
    </div>
  );
}
