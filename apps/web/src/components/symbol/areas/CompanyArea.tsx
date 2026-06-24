"use client";

/**
 * CompanyArea — the per-symbol "Company" area (redesign / area-nav IA, M1).
 *
 * M1 scope: relocate `tabs/QualityTab` VERBATIM (financials & quality content)
 * into its own area. The plain-English "what it does" description + key-facts
 * header is M2 — a clear seam is left at the top (see the comment) and NOT
 * built here.
 *
 * Flag-gated by the caller (SymbolPage mounts this only under useRedesign()).
 */

import React from "react";
import { QualityTab } from "../tabs/QualityTab";
import type { LazySection } from "../useSymbolData";

export type CompanyAreaProps = {
  symbol: string;
  data: any;
  forensic?: any | null;
  segments?: any | null;
  financialsHistory?: any | null;
  guidanceTrackRecord?: any | null;
  guidanceTrajectory?: any | null;
  transcriptSignals?: any | null;
  lazyLoad?: (section: LazySection) => void;
};

export function CompanyArea({
  symbol,
  data,
  forensic,
  segments,
  financialsHistory,
  guidanceTrackRecord,
  guidanceTrajectory,
  transcriptSignals,
  lazyLoad,
}: CompanyAreaProps) {
  return (
    <div style={{ paddingTop: 4 }}>
      {/* M2 SEAM — the plain-English "what it does" description + key-facts grid
          (getCompanyProfile → CompanyDescription) lands HERE, above QualityTab.
          Deliberately not built in M1. */}
      <QualityTab
        data={data}
        forensic={forensic}
        segments={segments}
        financialsHistory={financialsHistory}
        guidanceTrackRecord={guidanceTrackRecord}
        guidanceTrajectory={guidanceTrajectory}
        transcriptSignals={transcriptSignals}
        lazyLoad={lazyLoad}
        symbol={symbol}
      />
    </div>
  );
}
