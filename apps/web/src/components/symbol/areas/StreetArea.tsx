"use client";

/**
 * StreetArea — the per-symbol "Street" area (redesign / area-nav IA).
 *
 * M1 PLACEHOLDER ONLY. The full Street consolidation (StreetConsensusCard +
 * ConsensusTrendPanel + ConsensusDispersionCard + the deep Dawo-vs-Street
 * divergence + the unsurfaced street signals) is M3, and M3 must land AFTER
 * the in-flight `StreetConsensusCard` $139 fix merges. We deliberately do NOT
 * move the Street components or touch StreetConsensusCard in this milestone —
 * the Brief keeps its compact Dawo-vs-Street + ConsensusTrend/Dispersion for
 * now.
 *
 * Flag-gated by the caller (SymbolPage mounts this only under useRedesign()).
 */

import React from "react";

export function StreetArea({ symbol }: { symbol: string }) {
  return (
    <div style={{ paddingTop: 16 }}>
      <div
        style={{
          padding: "20px 22px",
          background: "var(--card)",
          border: "1px solid var(--border)",
          borderRadius: 12,
          color: "var(--text-2)",
          fontSize: "0.85rem",
          lineHeight: 1.55,
        }}
      >
        <div
          className="rd-display"
          style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", marginBottom: 6 }}
        >
          The consolidated Street view is coming
        </div>
        The full Wall-Street consensus for {symbol} — ratings &amp; target distribution, estimate
        revisions, dispersion and beat/miss history — is being brought together here. For now you
        can find the compact Dawo-vs-Street comparison and the consensus trends in the Brief.
      </div>
    </div>
  );
}
