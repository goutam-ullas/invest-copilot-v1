"use client";

import { useEffect, useState } from "react";
import { portfolioEnrichedHoldings, watchlistGet, getAdvisorUsage } from "@/lib/client";
import type { EnrichedHolding } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function ResearchScreen({ onOpenResearch }: Props) {
  const { planTier } = useAuth();
  const isPro = planTier && planTier !== "starter";

  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [watchlist, setWatchlist] = useState<any[]>([]);
  const [usage, setUsage] = useState<{ used: number; limit: number; remaining: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          getAdvisorUsage().catch(() => null),
          portfolioEnrichedHoldings().catch(() => null),
          watchlistGet().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled" && results[0].value) {
          setUsage(results[0].value.research || null);
        }
        if (results[1].status === "fulfilled" && results[1].value) {
          setHoldings(results[1].value?.holdings || results[1].value || []);
        }
        if (results[2].status === "fulfilled" && results[2].value) {
          setWatchlist(results[2].value?.items || []);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const sym = searchQuery.trim().toUpperCase();
    if (sym) {
      onOpenResearch(sym);
      setSearchQuery("");
    }
  };

  if (loading) return <div className="screenLoading">Loading research hub...</div>;

  const coverageBadge = (h: EnrichedHolding) => {
    const tier = h.coverage_tier;
    if (tier === "active_coverage") return <span className="coverageBadge coverageBadgeActive">Active</span>;
    if (tier === "watching") return <span className="coverageBadge coverageBadgeWatching">Watching</span>;
    return <span className="coverageBadge coverageBadgeNone">Not covered</span>;
  };

  const verdictBadge = (h: EnrichedHolding) => {
    const view = h.analyst_view_raw;
    if (view === "POSITIVE") return <span className="holdingsVerdict verdictBuy">BUY</span>;
    if (view === "NEGATIVE") return <span className="holdingsVerdict verdictTrim">TRIM</span>;
    if (view === "NEUTRAL") return <span className="holdingsVerdict verdictHold">HOLD</span>;
    return null;
  };

  return (
    <div className="researchScreen">
      {/* ══════════════════════════════════════════
          USAGE BAR
          ══════════════════════════════════════════ */}
      <section className="researchUsage">
        {isPro ? (
          <div className="usageBarPro">
            <span className="usageBarProBadge">PRO</span>
            <span>Unlimited deep research</span>
          </div>
        ) : usage ? (
          <div className="usageBarStarter">
            <div className="usageBarTrack">
              <div
                className="usageBarFill"
                style={{ width: `${Math.min((usage.used / Math.max(usage.limit, 1)) * 100, 100)}%` }}
              />
            </div>
            <span className="usageBarLabel">
              {usage.used}/{usage.limit} research slots used today
              {usage.remaining <= 2 && usage.remaining > 0 && " — running low"}
              {usage.remaining <= 0 && " — limit reached"}
            </span>
            {usage.remaining <= 2 && (
              <a href="/settings" className="usageBarUpgrade">Upgrade to Pro for unlimited →</a>
            )}
          </div>
        ) : null}
      </section>

      {/* ══════════════════════════════════════════
          SEARCH
          ══════════════════════════════════════════ */}
      <section className="researchSearchSection">
        <form onSubmit={handleSearch} className="researchSearchForm">
          <input
            type="text"
            className="researchSearchInput"
            placeholder="Research any stock or ETF..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <button type="submit" className="researchSearchBtn" disabled={!searchQuery.trim()}>
            Research →
          </button>
        </form>
      </section>

      {/* ══════════════════════════════════════════
          YOUR HOLDINGS
          ══════════════════════════════════════════ */}
      {holdings.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Your holdings</h2>
          <div className="researchGrid">
            {holdings.map((h) => (
              <div
                key={h.symbol}
                className="researchCard"
                onClick={() => onOpenResearch(h.symbol)}
              >
                <div className="researchCardTop">
                  <div className="researchCardSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    {coverageBadge(h)}
                  </div>
                  {verdictBadge(h)}
                </div>
                <div className="researchCardMeta">
                  {h.sector && <span className="researchCardSector">{h.sector}</span>}
                  {h.current_weight != null && (
                    <span className="researchCardWeight">{h.current_weight.toFixed(1)}% of portfolio</span>
                  )}
                </div>
                <button
                  className="researchCardBtn"
                  onClick={(e) => { e.stopPropagation(); onOpenResearch(h.symbol); }}
                >
                  Deep research →
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════
          WATCHLIST
          ══════════════════════════════════════════ */}
      {watchlist.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Watchlist</h2>
          <div className="researchGrid">
            {watchlist.map((w: any) => (
              <div
                key={w.symbol}
                className="researchCard"
                onClick={() => onOpenResearch(w.symbol)}
              >
                <div className="researchCardTop">
                  <span className="htSymbol">{w.symbol}</span>
                  {w.analyst_view && (
                    <span className={`holdingsVerdict ${w.analyst_view === "POSITIVE" ? "verdictBuy" : w.analyst_view === "NEGATIVE" ? "verdictTrim" : "verdictHold"}`}>
                      {w.analyst_view === "POSITIVE" ? "BUY" : w.analyst_view === "NEGATIVE" ? "TRIM" : "HOLD"}
                    </span>
                  )}
                </div>
                {w.notes && <p className="researchCardNotes">{w.notes}</p>}
                <button
                  className="researchCardBtn"
                  onClick={(e) => { e.stopPropagation(); onOpenResearch(w.symbol); }}
                >
                  Deep research →
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Empty state */}
      {holdings.length === 0 && watchlist.length === 0 && (
        <div className="researchEmpty">
          <p>Import your portfolio to see research for your holdings, or search for any stock above.</p>
        </div>
      )}
    </div>
  );
}
