"use client";

/**
 * SourcesArea — the per-symbol "Sources" area (redesign / area-nav IA, M1).
 *
 * Relocates `shared/SourcesIndependencePanel` (the evidence-independence ledger
 * that was the Brief's tail `sources` FlowSection) into its own area. The caller
 * only makes the Sources segment selectable when an evidence ledger is present
 * (`evidence_provenance || evidence_buckets`), but we gate again here so a stray
 * mount renders nothing rather than an empty shell.
 *
 * Flag-gated by the caller (SymbolPage mounts this only under useRedesign()).
 */

import React from "react";
import { SourcesIndependencePanel } from "../shared/SourcesIndependencePanel";

export function SourcesArea({ data }: { data: any }) {
  if (!(data?.evidence_provenance || data?.evidence_buckets)) return null;
  return (
    <div style={{ paddingTop: 12 }}>
      <SourcesIndependencePanel
        ledger={data.evidence_provenance}
        buckets={data.evidence_buckets}
        embedded
      />
    </div>
  );
}
