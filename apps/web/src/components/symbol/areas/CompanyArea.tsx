"use client";

/**
 * CompanyArea — the per-symbol "Company" area (redesign / area-nav IA).
 *
 * M1: relocated `tabs/QualityTab` VERBATIM (financials & quality content) into
 * its own area.
 * M2: leads with the plain-English "what it does" description + key-facts grid
 * (CompanyDescription), THEN the relocated QualityTab below it.
 *
 * Flag-gated by the caller (SymbolPage mounts this only under useRedesign()).
 */

import React from "react";
import { QualityTab } from "../tabs/QualityTab";
import { CompanyDescription } from "../company/CompanyDescription";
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
    <div style={{ display: "flex", flexDirection: "column", gap: 22, paddingTop: 4 }}>
      {/* M2 — the plain-English "what it does" description + key-facts grid,
          above the relocated financials & quality content. Lazy-fetches on
          mount (Company area only mounts when active); renders nothing when no
          profile/description is available. */}
      <CompanyDescription symbol={symbol} />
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
