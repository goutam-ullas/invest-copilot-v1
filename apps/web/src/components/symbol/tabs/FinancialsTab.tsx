"use client";

/**
 * FinancialsTab — Phase 7 PR3. Segment donut + mix trend.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { SegmentRevenueDonut } from "../financials/SegmentRevenueDonut";
import { SegmentMixTrend } from "../financials/SegmentMixTrend";

export type FinancialsTabProps = {
  segments: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function FinancialsTab({ segments, lazyLoad }: FinancialsTabProps) {
  useEffect(() => {
    lazyLoad("segments");
  }, [lazyLoad]);

  const latest = segments?.latest || [];
  const history = segments?.history || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24, padding: "16px 0 32px" }}>
      <SegmentRevenueDonut segments={latest} />
      <SegmentMixTrend history={history} />
    </div>
  );
}
