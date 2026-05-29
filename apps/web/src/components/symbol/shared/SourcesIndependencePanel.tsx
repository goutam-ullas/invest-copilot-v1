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
import { CitationPill } from "./CitationPill";
import { SourceBuckets } from "./SourceCard";
import type { GlossaryTerm } from "@/lib/glossary";
import type { EvidenceBuckets } from "@/lib/symbolTypes";
import { TYPE, RADIUS, SPACE, SURFACE, tone } from "../system/tokens";

// Collapse repeat blocks (the LA often cites the same source under one
// class more than once) to one chip; keep the first that carries a link.
function dedupeByBlock(items: LedgerBlock[]): LedgerBlock[] {
  const seen = new Map<string, LedgerBlock>();
  for (const it of items) {
    const key = (it.block || "").trim().toLowerCase();
    if (!key) continue;
    const prev = seen.get(key);
    if (!prev) seen.set(key, it);
    else if (!prev.source_url && it.source_url) seen.set(key, it);
  }
  return [...seen.values()];
}

// Bar segment color per provenance class (independent/market read as
// "outside checks" in good/accent tones; company/model in caution/muted).
const CLASS_BAR: Record<string, string> = {
  independent: tone("good"),
  market_derived: "var(--accent-text, #1A8FD4)",
  self_reported: tone("caution"),
  derived: "var(--muted, #9ca3af)",
};

type LedgerBlock = {
  block: string;
  provenance: string;
  source_url?: string | null;
  source_tier?: string | null;
  trust_score?: number | null;
  /** Phase B — verifiable identifiers (provider + as-of + landing URL). */
  provider?: string | null;
  as_of?: string | null;
  provider_url?: string | null;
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
  buckets,
  embedded = false,
}: {
  ledger?: EvidenceLedger | null;
  /** Evidence Ledger v2 — rich per-claim source cards grouped into the three
   *  reader-facing buckets. When present, the panel renders SourceCards with
   *  verbatim excerpts / concrete datapoints instead of bare label pills. */
  buckets?: EvidenceBuckets | null;
  /** When inside a <Section> that already renders the title, skip the
   *  panel's own title + outer border so it doesn't double up. */
  embedded?: boolean;
}) {
  const hasV2 = !!(buckets && buckets.buckets && buckets.buckets.length);
  if (!hasV2 && (!ledger || !ledger.total_blocks)) return null;
  const ratio = Math.round((ledger?.independence_ratio || 0) * 100);
  const blocks = ledger?.blocks || [];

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
      {ledger?.total_blocks ? (
      <div style={TYPE.body}>
        <strong>{ratio}%</strong> of the evidence behind this analysis is independent or market-derived
        <span style={{ color: "var(--muted)" }}>
          {" "}({ledger.independent_blocks ?? 0} of {ledger.total_blocks} sources)
        </span>
      </div>
      ) : null}

      {/* Glanceable composition: one stacked bar + a counts legend, so the
          mix reads at a glance rather than as a sentence. */}
      {ledger?.total_blocks ? (() => {
        const counts = ledger.counts || {};
        const total = ledger.total_blocks || 0;
        if (!total) return null;
        const segs = CLASS_ORDER.map((cls) => ({ cls, n: counts[cls] || 0 })).filter((s) => s.n > 0);
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", height: 8, borderRadius: 999, overflow: "hidden", background: SURFACE.borderSoft }}>
              {segs.map((s) => (
                <div
                  key={s.cls}
                  title={`${CLASS_LABEL[s.cls] || s.cls}: ${s.n}`}
                  style={{ width: `${(s.n / total) * 100}%`, background: CLASS_BAR[s.cls] || "var(--muted)" }}
                />
              ))}
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
              {segs.map((s) => (
                <span key={s.cls} style={{ ...TYPE.caption, display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <span aria-hidden style={{ width: 8, height: 8, borderRadius: 2, background: CLASS_BAR[s.cls] || "var(--muted)" }} />
                  {CLASS_LABEL[s.cls] || s.cls} {s.n}
                </span>
              ))}
            </div>
          </div>
        );
      })() : null}

      {/* Evidence Ledger v2 — rich source cards grouped into the three
          reader-facing buckets, each with a verbatim excerpt or concrete
          datapoint + a working deep link. Legacy rows fall through to the
          dedup pill rows below. */}
      {hasV2 ? (
        <SourceBuckets buckets={buckets!.buckets} />
      ) : (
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
                {dedupeByBlock(items).map((i, idx) => {
                  // Plain-English: name the source + the institutional data
                  // provider + freshness. No tier jargon, no homepage links.
                  const via = [
                    i.provider ? `Via ${i.provider}` : "",
                    i.as_of ? `as of ${i.as_of}` : "",
                  ].filter(Boolean).join(" · ");
                  const tooltip = [i.block, via].filter(Boolean).join("\n");
                  return (
                    <CitationPill
                      key={idx}
                      label={i.block}
                      tooltip={tooltip}
                      url={i.source_url || null}
                      compact
                    />
                  );
                })}
              </span>
            </div>
          );
        })}
      </div>
      )}
      <div style={TYPE.caption}>
        Independent = third parties with no company-narrative incentive (sell-side, news,
        regulators, peer cross-read). Company-reported = the company&apos;s own filings/guidance,
        which we test rather than take at face value.
      </div>
    </div>
  );
}
