"use client";

/**
 * OpportunitiesScreen — canonical Opportunities surface.
 *
 * Curated feed of investment ideas (distinct from symbol-first Research).
 * 2026-05-23: enriched to be a self-contained discovery surface — users
 * naturally land here to BOTH screen/research a name AND browse ranked
 * ideas, so it now carries:
 *   - the hybrid search bar (ticker lookup → research; NL phrase → screener
 *     with inline results) — same as Research;
 *   - the richer filter set (channel + sort + sector + deep-only) and
 *     compare mode that previously only lived in Research's "Explore Next".
 */

import { useEffect, useState, useMemo, useCallback } from "react";
import { opportunities } from "@/lib/client";
import type { UnifiedOpportunity, OpportunitiesResponse } from "@/lib/types";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { OpportunityFilters, filterAndSortOpportunities } from "@/components/opportunities/OpportunityFilters";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { CompareTable } from "@/components/shared/CompareTable";
import { fmtFilterChip } from "@/lib/screenerFilters";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
};

// One-click preset screens — exercise the real screener capabilities
// (literal PEG / EPS-growth, market-cap thresholds, sector + factor scores).
const SCREEN_PRESETS: { label: string; query: string }[] = [
  { label: "GARP", query: "GARP: EPS growth >= 15%, PEG < 1.5, market cap > $5B" },
  { label: "Quality value", query: "large-cap quality value stocks with P/E under 18" },
  { label: "Dividend income", query: "dividend stocks with yield above 3%, market cap > $10B" },
  { label: "High growth tech", query: "technology stocks with EPS growth >= 20%" },
  { label: "Cheap large caps", query: "large cap stocks with P/E under 15" },
  { label: "Momentum leaders", query: "large-cap momentum stocks" },
];

export function OpportunitiesScreen({ onOpenResearch }: Props) {
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [meta, setMeta] = useState<OpportunitiesResponse["meta"]>({});
  const [loading, setLoading] = useState(true);

  // NL screener (search bar) state
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);

  // Filters (default sort by upside — the "biggest potential first" instinct)
  const [oppChannel, setOppChannel] = useState<string>("all");
  const [oppSort, setOppSort] = useState<string>("upside");
  const [oppSector, setOppSector] = useState<string>("all");
  const [oppDeepOnly, setOppDeepOnly] = useState(false);

  // Compare mode
  const [compareSet, setCompareSet] = useState<Set<string>>(new Set());
  const [showCompare, setShowCompare] = useState(false);

  const toggleCompare = useCallback((symbol: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setCompareSet((prev) => {
      const next = new Set(prev);
      if (next.has(symbol)) next.delete(symbol);
      else if (next.size < 4) next.add(symbol);
      return next;
    });
  }, []);

  const filteredOpps = useMemo(
    () => filterAndSortOpportunities(opps, oppChannel as any, oppSort as any, oppSector, oppDeepOnly),
    [opps, oppChannel, oppSort, oppSector, oppDeepOnly]
  );

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r) => {
        if (cancelled) return;
        setOpps((r?.opportunities || []) as UnifiedOpportunity[]);
        setMeta(r?.meta || {});
      })
      .catch(() => { if (!cancelled) setOpps([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  return (
    <div style={{ padding: "24px 28px 48px", maxWidth: 1280, margin: "0 auto" }}>
      <header style={{ marginBottom: 16 }}>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700, color: "var(--text)", margin: 0,
          display: "flex", alignItems: "center", gap: 8 }}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
          </svg>
          Opportunities
        </h1>
        <p style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4, marginBottom: 0, lineHeight: 1.5 }}>
          Search a stock or describe a screen, or browse ideas surfaced by Dawo's
          pipeline alongside the Street's view. Research output, not personalized buy calls.
        </p>
      </header>

      {/* ── Hybrid search / screener ─────────────────────────────── */}
      <div style={{ position: "relative", marginBottom: 4 }}>
        <ResearchSearchBar
          onSelectSymbol={(ticker) => onOpenResearch(ticker)}
          onScreenResults={setScreenResult}
          onScreenLoading={setScreenLoading}
          presets={SCREEN_PRESETS}
        />
      </div>

      {/* ── Inline screener results ──────────────────────────────── */}
      {(screenLoading || screenResult) && (
        <div style={{ marginTop: 12, marginBottom: 12 }}>
          {screenLoading ? (
            <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
              Screening…
            </div>
          ) : screenResult && !screenResult.ok ? (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--tone-bad, #f87171)" }}>
                {screenResult.error || "Screen failed. Try rephrasing your criteria."}
              </span>
              <button onClick={() => setScreenResult(null)} style={clearBtn}>Clear</button>
            </div>
          ) : screenResult ? (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between",
                gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
                    {(screenResult.total_matches ?? screenResult.results?.length ?? 0)} matches
                  </span>
                  {(screenResult.filters_applied || []).map((f, i) => (
                    <span key={i} style={{ fontSize: "0.66rem", color: "var(--muted)",
                      background: "rgba(255,255,255,0.05)", borderRadius: 6, padding: "2px 7px", whiteSpace: "nowrap" }}>
                      {fmtFilterChip(f)}
                    </span>
                  ))}
                </div>
                <button onClick={() => setScreenResult(null)} style={clearBtn}>Clear</button>
              </div>
              {Array.isArray(screenResult.results) && screenResult.results.length > 0 ? (
                <ScreenerResultsTable
                  results={screenResult.results as any}
                  totalMatches={screenResult.total_matches}
                  onOpenResearch={(sym) => onOpenResearch(sym)}
                />
              ) : (
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "8px 0" }}>
                  No matches. Try broadening the criteria.
                </div>
              )}
            </>
          ) : null}
        </div>
      )}

      {/* ── Ideas feed (filters + compare + grid) ────────────────── */}
      {opps.length > 0 ? (
        <section style={{ marginTop: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <h2 style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", margin: 0 }}>
              Ideas <span style={{ color: "var(--muted)", fontWeight: 500 }}>({filteredOpps.length})</span>
            </h2>
            {compareSet.size >= 2 && (
              <button onClick={() => setShowCompare((v) => !v)} style={{
                fontSize: "0.72rem", fontWeight: 600, color: "var(--accent, #1A8FD4)",
                background: "rgba(51,136,204,0.1)", border: "1px solid rgba(51,136,204,0.25)",
                borderRadius: 8, padding: "5px 12px", cursor: "pointer",
              }}>
                {showCompare ? "Hide comparison" : `Compare (${compareSet.size})`}
              </button>
            )}
          </div>
          <OpportunityFilters
            opportunities={opps}
            activeChannel={oppChannel as any}
            onChannelChange={(ch) => setOppChannel(ch)}
            sortField={oppSort as any}
            onSortChange={(s) => setOppSort(s)}
            activeSector={oppSector}
            onSectorChange={(s) => setOppSector(s)}
            deepOnly={oppDeepOnly}
            onDeepOnlyChange={setOppDeepOnly}
          />
          {showCompare && compareSet.size >= 2 && (
            <CompareTable
              symbols={Array.from(compareSet)}
              onClose={() => { setShowCompare(false); setCompareSet(new Set()); }}
              onOpenResearch={onOpenResearch}
            />
          )}
          <div className="researchCardGrid">
            {filteredOpps.map((o) => (
              <OpportunityCard
                key={o.symbol}
                opportunity={o}
                onOpenResearch={onOpenResearch}
                compareSelected={compareSet.has(o.symbol)}
                onToggleCompare={toggleCompare}
              />
            ))}
          </div>
        </section>
      ) : (
        <div style={{ padding: "32px 0", fontSize: "0.85rem", color: "var(--muted)", textAlign: "center" }}>
          {loading
            ? "Loading ideas…"
            : meta?.deep_analyzed_count
              ? "No ranked ideas right now — try a screen above."
              : "No ideas yet. Use the search above to screen for stocks."}
        </div>
      )}
    </div>
  );
}

const clearBtn: React.CSSProperties = {
  fontSize: "0.72rem", color: "var(--muted)", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 8, padding: "4px 10px", cursor: "pointer",
};
