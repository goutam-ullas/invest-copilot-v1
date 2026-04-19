"use client";

/**
 * CatalystsTab — Phase 7 PR3. Composes CatalystTimeline +
 * ManagementCredibility + GuidanceTrajectoryChart + TranscriptSignalsPanel.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { CatalystTimeline } from "../catalysts/CatalystTimeline";
import { ManagementCredibility } from "../catalysts/ManagementCredibility";
import { GuidanceTrajectoryChart } from "../catalysts/GuidanceTrajectoryChart";
import { TranscriptSignalsPanel } from "../catalysts/TranscriptSignalsPanel";

export type CatalystsTabProps = {
  catalystsPlus: any | null;
  guidanceTrackRecord: any | null;
  guidanceTrajectory: any | null;
  transcriptSignals: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function CatalystsTab({
  catalystsPlus,
  guidanceTrackRecord,
  guidanceTrajectory,
  transcriptSignals,
  lazyLoad,
}: CatalystsTabProps) {
  useEffect(() => {
    lazyLoad("catalysts_plus");
    lazyLoad("guidance_track_record");
    lazyLoad("guidance_trajectory");
    lazyLoad("transcript_signals");
  }, [lazyLoad]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24, padding: "16px 0 32px" }}>
      <CatalystTimeline items={catalystsPlus?.items || []} />
      <ManagementCredibility record={guidanceTrackRecord?.record} />
      <GuidanceTrajectoryChart
        trajectory={guidanceTrajectory?.trajectory}
        latestTranscript={transcriptSignals?.signals}
      />
      <TranscriptSignalsPanel signals={transcriptSignals?.signals} />
    </div>
  );
}
