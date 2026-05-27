"use client";

/**
 * SourcesIndependencePanel — page-level evidence-independence disclosure.
 *
 * Surfaces the briefing-level provenance ledger (backend
 * `evidence_provenance.py`, persisted as `data.evidence_provenance`): the
 * independence ratio + the source-class mix behind the whole analysis. This
 * is what substantiates the public claim that the analyst uses independent
 * sources in addition to SEC filings — shown honestly, including which inputs
 * are the company's own (to be tested, not trusted).
 *
 * Renders nothing when the ledger is absent (pre-ledger rows / ETFs).
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import { humanizeSourceTier } from "@/lib/format";
import type { GlossaryTerm } from "@/lib/glossary";
import { TYPE, RADIUS, SPACE, SURFACE } from "../system/tokens";

type LedgerBlock = {
  block: string;
  provenance: string;
  source_url?: string | null;
  source_tier?: string | null;
  trust_score?: number | null;
};
export type EvidenceLedger = {
  blocks?: LedgerBlock[];
  counts?: Record<string, number>;
  total_blocks?: number;
  independent_blocks?: number;
  independence_ratio?: number;
};

const CLASS_LABEL: Record<string, string> = {
  independent: "Independent",
  market_derived: "Market-derived",
  self_reported: "Company-reported",
  derived: "Model-derived",
};
// Same plain-English glossary vocabulary the per-scenario ScenarioEvidence
// groups use, so the page-level panel and the cards speak one language.
const CLASS_JARGON: Record<string, GlossaryTerm> = {
  independent: "evidence_independent",
  market_derived: "evidence_market_derived",
  self_reported: "evidence_company_reported",
  derived: "evidence_model_derived",
};
const CLASS_ORDER = ["independent", "market_derived", "self_reported", "derived"];

export function SourcesIndependencePanel({
  ledger,
  embedded = false,
}: {
  ledger?: EvidenceLedger | null;
  /** When inside a <Section> that already renders the title, skip the
   *  panel's own title + outer border so it doesn't double up. */
  embedded?: boolean;
}) {
  if (!ledger || !ledger.total_blocks) return null;
  const ratio = Math.round((ledger.independence_ratio || 0) * 100);
  const blocks = ledger.blocks || [];

  const wrapStyle: React.CSSProperties = embedded
    ? { display: "flex", flexDirection: "column", gap: SPACE.md }
    : {
        border: `1px solid ${SURFACE.border}`,
        borderRadius: RADIUS.card,
        padding: "14px 16px",
        display: "flex",
        flexDirection: "column",
        gap: SPACE.md,
      };

  return (
    <div style={wrapStyle}>
      {!embedded && <div style={TYPE.cardTitle}>Sources &amp; independence</div>}
      <div style={TYPE.body}>
        <strong>{ratio}%</strong> of the evidence behind this analysis is independent or market-derived
        <span style={{ color: "var(--muted)" }}>
          {" "}({ledger.independent_blocks ?? 0} of {ledger.total_blocks} sources)
        </span>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
        {CLASS_ORDER.map((cls) => {
          const items = blocks.filter((b) => b.provenance === cls);
          if (!items.length) return null;
          return (
            <div key={cls} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
              <span style={{ ...TYPE.caption, minWidth: 130, display: "inline-flex", alignItems: "center", gap: 4 }}>
                {CLASS_LABEL[cls] || cls}
                {CLASS_JARGON[cls] && <Jargon term={CLASS_JARGON[cls]} iconOnly />}
              </span>
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {items.map((i, idx) => {
                  const tier = i.source_tier
                    ? ` · ${humanizeSourceTier(i.source_tier)}`
                    : "";
                  const title = `${i.block}${tier}`;
                  return i.source_url ? (
                    <a
                      key={idx}
                      href={i.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={title}
                      style={{ ...TYPE.body, color: "var(--accent-text, #1A8FD4)", textDecoration: "none" }}
                    >
                      {i.block} ↗
                    </a>
                  ) : (
                    <span key={idx} title={title} style={TYPE.body}>
                      {i.block}
                    </span>
                  );
                })}
              </span>
            </div>
          );
        })}
      </div>
      <div style={TYPE.caption}>
        Independent = third parties with no company-narrative incentive (sell-side, news,
        regulators, peer cross-read). Company-reported = the company&apos;s own filings/guidance,
        which we test rather than take at face value.
      </div>
    </div>
  );
}
