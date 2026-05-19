"use client";

/**
 * OpportunitiesScreen — canonical Opportunities surface (2026-05-19).
 *
 * Promoted from buried sub-sections in Portfolio + Analysis to a
 * first-class top-level tab. Curated feed of investment ideas is a
 * distinct primitive from symbol-first Research — Research is "tell me
 * about NVDA"; Opportunities is "what should I look at."
 *
 * Layout: title + tagline + OpportunitiesGrid (standard variant, full
 * deck, channel filter chips + sort dropdown live inside the grid).
 */

import { useEffect, useState } from "react";
import { opportunities } from "@/lib/client";
import type { UnifiedOpportunity, OpportunitiesResponse } from "@/lib/types";
import { OpportunitiesGrid } from "@/components/opportunities/OpportunitiesGrid";
import { type ResearchContext } from "@/components/opportunities/OpportunityCard";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
};

export function OpportunitiesScreen({ onOpenResearch }: Props) {
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [meta, setMeta] = useState<OpportunitiesResponse["meta"]>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r) => {
        if (cancelled) return;
        setOpps((r?.opportunities || []) as UnifiedOpportunity[]);
        setMeta(r?.meta || {});
      })
      .catch(() => {
        if (!cancelled) setOpps([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div style={{ padding: "24px 28px 48px", maxWidth: 1280, margin: "0 auto" }}>
      <header style={{ marginBottom: 20 }}>
        <h1
          style={{
            fontSize: "1.5rem",
            fontWeight: 700,
            color: "var(--text)",
            margin: 0,
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
          </svg>
          Opportunities
        </h1>
        <p
          style={{
            fontSize: "0.82rem",
            color: "var(--muted)",
            marginTop: 4,
            marginBottom: 0,
            lineHeight: 1.5,
          }}
        >
          Investment ideas surfaced by Dawo's analysis pipeline, alongside the
          Street's view. Filter by channel or sort to find names worth a closer
          look. Research output, not personalized buy calls.
        </p>
      </header>

      <OpportunitiesGrid
        opportunities={opps}
        onOpenResearch={onOpenResearch}
        variant="standard"
        emptyState={{
          deepAnalyzedCount: meta?.deep_analyzed_count,
          isLoaded: !loading,
        }}
      />
    </div>
  );
}
