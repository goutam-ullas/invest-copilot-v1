"use client";

import React, { useState, useEffect, useCallback } from "react";
import { opportunities } from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { SCREEN_PRESETS, fmtFilterChip } from "@/lib/screenerFilters";

type Props = {
  // Carries the candidate context so the deep dive opens mid-thread.
  onOpenSymbol: (symbol: string, context?: ResearchContext) => void;
};

const clearBtn: React.CSSProperties = {
  fontSize: "0.72rem", color: "var(--muted)", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 8, padding: "4px 10px", cursor: "pointer",
};

export function IdeasView({ onOpenSymbol }: Props) {
  const [opps, setOpps] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  // Hybrid ticker type-ahead OR candidate filter with preset chips
  // (GARP, Quality value, …), mirroring the Research surface.
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);
  const { sendMessage } = useChat();
  const { isWatched, toggle: toggleWatch } = useWatchlist();

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r: any) => {
        if (!cancelled) setOpps(r?.opportunities || []);
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const askDawo = useCallback((prompt: string) => {
    sendMessage(prompt, { screen: "opportunities" });
  }, [sendMessage]);

  return (
    <div style={{ padding: "8px 12px" }}>
      {/* Research a ticker OR describe a candidate filter — preset chips render below. */}
      <div style={{ position: "relative", marginTop: 4, marginBottom: 4 }}>
        <ResearchSearchBar
          onSelectSymbol={(ticker) => onOpenSymbol(ticker)}
          onScreenResults={setScreenResult}
          onScreenLoading={setScreenLoading}
          presets={SCREEN_PRESETS}
        />
      </div>

      {/* ── Inline candidate-filter results ──────────────────────── */}
      {(screenLoading || screenResult) && (
        <div style={{ marginTop: 12, marginBottom: 12 }}>
          {screenLoading ? (
            <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
              Filtering candidates…
            </div>
          ) : screenResult && !screenResult.ok ? (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--tone-bad, #f87171)" }}>
                {screenResult.error || "Filter failed. Try rephrasing your criteria."}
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
                      background: "var(--bg-inset)", borderRadius: 6, padding: "2px 7px", whiteSpace: "nowrap" }}>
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
                  onOpenResearch={(sym) => onOpenSymbol(sym)}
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

      {/* ── Research candidates ──────────────────────────────────── */}
      {loading ? (
        <div style={{ padding: "20px 0", color: "var(--muted)" }}>Loading research candidates...</div>
      ) : opps.length === 0 ? (
        <div style={{ padding: "20px 0", color: "var(--muted)" }}>
          No research candidates yet. Research a ticker or test a candidate filter above.
        </div>
      ) : (
        <>
          {/* The shared Research ViewHeader titles this view — keep just a plain,
              non-uppercase count caption (no duplicate ALL-CAPS title). */}
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", padding: "8px 0 8px" }}>
            {opps.length} candidates to examine
          </div>
          <div className="researchCardGrid">
            {opps.map((o: any) => (
              <OpportunityCard
                key={o.symbol}
                opportunity={o}
                onOpenResearch={onOpenSymbol}
                isWatched={isWatched(o.symbol)}
                onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
                onAskDawo={askDawo}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
