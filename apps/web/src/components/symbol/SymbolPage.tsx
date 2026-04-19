"use client";

/**
 * SymbolPage — Phase 7 top-level orchestrator for the per-symbol page.
 *
 * Owns:
 *   - The hero (SymbolHero: identity + compass + verdict)
 *   - The tab bar (5 tabs; PR1 only Thesis renders content)
 *   - Per-tab content. PR1 drops the legacy SymbolCard body under Thesis
 *     unchanged. PR2+ replaces each tab with its own dedicated content.
 *
 * Kept in one file for PR1 so review is easy; expect this to thin out
 * as each tab gets its own component in subsequent PRs.
 */

import React, { useMemo, useState } from "react";
import { LoadingState } from "@/components/shared/LoadingState";
import { normalizeHolding, type HoldingSnapshot } from "@/lib/signals";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import { SymbolCard } from "./SymbolCard";
import { useSymbolData } from "./useSymbolData";
import { SymbolHero } from "./hero/SymbolHero";
import { TabBar, useHashTab, type SymbolTab } from "./tabs/TabBar";

type Props = {
  symbol: string;
  holdingData?: any | null;
  context?: ResearchContext | null;
  onAskDawo?: (prompt: string) => void;
  onRefresh?: () => void;
  onClose?: () => void;
};

export function SymbolPage({
  symbol,
  holdingData,
  context,
  onAskDawo,
  onRefresh,
  onClose,
}: Props) {
  const holding: HoldingSnapshot | null = useMemo(
    () => normalizeHolding(holdingData),
    [holdingData],
  );
  const held = holding != null && holding.qty != null;

  const { data, priceSeries, loading } = useSymbolData(symbol, held);

  const [tab, setTab] = useHashTab("thesis");

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }
  if ((data as any)?.status === "pending") {
    const msg =
      (data as any)?.message ||
      `Running deep analysis for ${symbol} — typically ~2 minutes. Refresh shortly.`;
    return <LoadingState message={msg} variant="card" showProgress />;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* ───────────────── Hero ───────────────── */}
      <SymbolHero
        symbol={symbol}
        data={data}
        priceSeries={priceSeries}
        onCatalystClick={() => setTab("catalysts")}
        onVariantPerceptionClick={() => setTab("thesis")}
      />

      {/* ───────────────── Tab bar (sticky) ───────────────── */}
      <TabBar active={tab} onChange={setTab} />

      {/* ───────────────── Tab content ───────────────── */}
      <div style={{ paddingTop: 12 }}>
        {tab === "thesis" ? (
          // PR1: legacy SymbolCard body under Thesis tab.
          // The card's internal sticky SymbolHeader is duplicative with
          // our new SymbolHero — PR2 will cut the legacy body entirely,
          // so living with the redundancy in PR1 is the cheapest path.
          <SymbolCard
            symbol={symbol}
            holdingData={holdingData ?? undefined}
            context={context ?? undefined}
            onAskDawo={onAskDawo}
            onRefresh={onRefresh}
            onClose={onClose}
          />
        ) : (
          <ComingSoonTab tab={tab} />
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Coming-soon placeholder — PR1 only renders Thesis content.
// ---------------------------------------------------------------------------

function ComingSoonTab({ tab }: { tab: SymbolTab }) {
  const copy: Record<SymbolTab, { title: string; desc: string }> = {
    thesis: { title: "", desc: "" },
    valuation: {
      title: "Valuation — coming next",
      desc:
        "Scenario bars, football-field chart, reverse DCF, segment sum-of-parts waterfall, tornado sensitivity. Ships in Phase 7 PR 2.",
    },
    risks: {
      title: "Risks & Opportunities — coming next",
      desc:
        "Probability × magnitude heatmap from the filing-risks engine, opportunity heatmap with disruption_winner flag, forensic signals. Ships in Phase 7 PR 3.",
    },
    catalysts: {
      title: "Catalysts & Management — coming next",
      desc:
        "Catalyst timeline strip, management credibility (beat/miss track record), 4-quarter guidance trajectory, transcript signals. Ships in Phase 7 PR 3.",
    },
    financials: {
      title: "Financials — coming next",
      desc:
        "Segment revenue donut, 4-period segment mix trend, full scorecard detail, tax lots (held Pro). Ships in Phase 7 PR 3.",
    },
  };
  const c = copy[tab];
  if (!c.title) return null;
  return (
    <div
      style={{
        padding: "40px 24px",
        textAlign: "center",
        color: "var(--muted, #9ca3af)",
        fontSize: "0.9rem",
        lineHeight: 1.55,
        maxWidth: 540,
        margin: "20px auto",
        border: "1px dashed var(--border, rgba(255,255,255,0.1))",
        borderRadius: 12,
      }}
    >
      <div style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)", marginBottom: 8 }}>
        {c.title}
      </div>
      <div>{c.desc}</div>
    </div>
  );
}
