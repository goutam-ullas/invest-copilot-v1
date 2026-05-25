"use client";

import { useEffect, useState, useMemo, useCallback } from "react";
import { portfolioEnrichedHoldings, portfolioEnrichedHoldingsSWR, opportunities, getAdvisorUsage, analystResearch, watchlistGet } from "@/lib/client";
import type { EnrichedHolding, UnifiedOpportunity, WatchlistItem } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { CompareTable } from "@/components/shared/CompareTable";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { OpportunityFilters, filterAndSortOpportunities } from "@/components/opportunities/OpportunityFilters";
import { ResearchTabs } from "@/components/research/ResearchTabs";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { fmtFilterChip, SCREEN_PRESETS } from "@/lib/screenerFilters";
import { parseHash, type ResearchTab } from "@/lib/hashRoute";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
};

type SortMode = "verdict" | "conviction" | "sector" | "recent";

const VERDICT_ORDER: Record<string, number> = { POSITIVE: 0, NEUTRAL: 1, NEGATIVE: 2 };

function verdictLabel(view: string | undefined | null) {
  if (view === "POSITIVE") return "Undervalued";
  if (view === "NEGATIVE") return "Overvalued";
  if (view === "NEUTRAL") return "Fair value";
  return "";
}

function verdictClass(view: string | undefined | null) {
  if (view === "POSITIVE") return "verdictPositive";
  if (view === "NEGATIVE") return "verdictNegative";
  return "verdictNeutral";
}

function timeAgo(ts: string | null | undefined): string {
  if (!ts) return "";
  const diff = Date.now() - new Date(ts).getTime();
  const hours = Math.floor(diff / 3600000);
  if (hours < 1) return "Just now";
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export function ResearchScreen({ onOpenResearch }: Props) {
  const { planTier } = useAuth();
  const isPro = planTier && planTier !== "starter";

  // 2026-05-18 — sub-tab state. Mirrors `#research/macro` in the hash
  // so deep-linking + back/forward work. Defaults to "stocks" (the
  // existing surface). The hash listener below keeps the two in sync.
  const [activeTab, setActiveTab] = useState<ResearchTab>(() => {
    if (typeof window === "undefined") return "stocks";
    const parsed = parseHash(window.location.hash);
    return parsed.researchTab || "stocks";
  });

  useEffect(() => {
    function onHash() {
      const parsed = parseHash(window.location.hash);
      if (parsed.screen === "research") {
        setActiveTab(parsed.researchTab || "stocks");
      }
    }
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  function changeTab(tab: ResearchTab) {
    setActiveTab(tab);
    if (typeof window !== "undefined") {
      const target =
        tab === "macro" ? "#research/macro"
        : tab === "watchlist" ? "#research/watchlist"
        : "#research";
      if (window.location.hash !== target) {
        window.history.replaceState(null, "", target);
      }
    }
  }

  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [usage, setUsage] = useState<{ used: number; limit: number; remaining: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [sortMode, setSortMode] = useState<SortMode>("verdict");
  const [searchQuery, setSearchQuery] = useState("");
  // NL screener (search bar) results, rendered inline above the opportunities.
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);
  const [compareSet, setCompareSet] = useState<Set<string>>(new Set());
  const [showCompare, setShowCompare] = useState(false);
  // Watchlist tab data (enriched list from the backend; the shared
  // watched-symbol set lives in useWatchlist for the bookmark toggles).
  const { isWatched, toggle: toggleWatch, watched } = useWatchlist();
  const [wlItems, setWlItems] = useState<WatchlistItem[]>([]);
  const [wlLoading, setWlLoading] = useState(false);
  // Opportunity filter state
  const [oppChannel, setOppChannel] = useState<string>("all");
  const [oppSort, setOppSort] = useState<string>("score");
  const [oppSector, setOppSector] = useState<string>("all");
  const [oppDeepOnly, setOppDeepOnly] = useState(false);

  const filteredOpps = useMemo(() => {
    return filterAndSortOpportunities(opps, oppChannel as any, oppSort as any, oppSector, oppDeepOnly);
  }, [opps, oppChannel, oppSort, oppSector, oppDeepOnly]);

  const toggleCompare = useCallback((symbol: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setCompareSet(prev => {
      const next = new Set(prev);
      if (next.has(symbol)) next.delete(symbol);
      else if (next.size < 4) next.add(symbol);
      return next;
    });
  }, []);

  useEffect(() => {
    let cancelled = false;

    // SWR: return stale cached data instantly, refresh in background
    const stale = portfolioEnrichedHoldingsSWR((fresh) => {
      if (cancelled) return;
      setHoldings(fresh?.holdings || []);
      setLoading(false);
      setRefreshing(false);
    });

    if (stale?.holdings?.length) {
      // Instant render from cache
      setHoldings(stale.holdings);
      setLoading(false);
      setRefreshing(true);
    } else {
      // No cache — wait for fresh fetch (already fired by SWR above)
      // portfolioEnrichedHoldings deduplicates, so this is a no-op fetch
      portfolioEnrichedHoldings().then(r => {
        if (cancelled) return;
        setHoldings(r?.holdings || []);
      }).catch(() => {}).finally(() => {
        if (!cancelled) setLoading(false);
      });
    }

    // Independent: don't block holdings render
    getAdvisorUsage().then(r => { if (!cancelled) setUsage(r?.research || null); }).catch(() => {});

    // Unified opportunities — fast deterministic endpoint
    opportunities(10).then(r => {
      if (cancelled) return;
      setOpps(r?.opportunities || []);
    }).catch(() => {});

    return () => { cancelled = true; };
  }, []);

  // Load the enriched watchlist (price/day-change/verdict) when the
  // Watchlist tab is open. Re-fetches when the shared watched set
  // changes so add/remove from anywhere stays in sync.
  useEffect(() => {
    if (activeTab !== "watchlist") return;
    let cancelled = false;
    setWlLoading(true);
    watchlistGet()
      .then((r) => { if (!cancelled) setWlItems(r?.items || []); })
      .catch(() => { if (!cancelled) setWlItems([]); })
      .finally(() => { if (!cancelled) setWlLoading(false); });
    return () => { cancelled = true; };
  }, [activeTab, watched]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const sym = searchQuery.trim().toUpperCase();
    if (sym) {
      onOpenResearch(sym);
      setSearchQuery("");
    }
  };

  // Split into analyzed vs pending
  const analyzed = useMemo(() =>
    holdings.filter(h => h.analyst_view_raw),
    [holdings]
  );
  const pending = useMemo(() =>
    holdings.filter(h => !h.analyst_view_raw),
    [holdings]
  );

  // Sort analyzed holdings
  const sorted = useMemo(() => {
    const items = [...analyzed];
    switch (sortMode) {
      case "verdict":
        items.sort((a, b) => {
          const va = VERDICT_ORDER[a.analyst_view_raw || "NEUTRAL"] ?? 1;
          const vb = VERDICT_ORDER[b.analyst_view_raw || "NEUTRAL"] ?? 1;
          if (va !== vb) return va - vb;
          return (b.conviction || 0) - (a.conviction || 0);
        });
        break;
      case "conviction":
        items.sort((a, b) => (b.conviction || 0) - (a.conviction || 0));
        break;
      case "sector":
        items.sort((a, b) => (a.sector || "").localeCompare(b.sector || ""));
        break;
      case "recent":
        // Sort by run_ts if available, otherwise by symbol
        items.sort((a, b) => {
          const ta = (a as any).run_ts || "";
          const tb = (b as any).run_ts || "";
          return tb.localeCompare(ta);
        });
        break;
    }
    return items;
  }, [analyzed, sortMode]);

  // Group by verdict for verdict sort mode
  const verdictGroups = useMemo(() => {
    if (sortMode !== "verdict") return null;
    const groups: Record<string, EnrichedHolding[]> = { POSITIVE: [], NEUTRAL: [], NEGATIVE: [] };
    for (const h of sorted) {
      const v = h.analyst_view_raw || "NEUTRAL";
      if (!groups[v]) groups[v] = [];
      groups[v].push(h);
    }
    return groups;
  }, [sorted, sortMode]);

  // Group by sector for sector sort mode
  const sectorGroups = useMemo(() => {
    if (sortMode !== "sector") return null;
    const groups: Record<string, EnrichedHolding[]> = {};
    for (const h of sorted) {
      const s = h.sector || "Other";
      if (!groups[s]) groups[s] = [];
      groups[s].push(h);
    }
    return groups;
  }, [sorted, sortMode]);

  // Macro tab short-circuits the rest of the screen.
  if (activeTab === "macro") {
    return (
      <div className="researchScreen">
        <div className="researchHeader">
          <h1 className="researchTitle">Research</h1>
        </div>
        <ResearchTabs active={activeTab} onChange={changeTab} />
        <MacroResearchPanel />
      </div>
    );
  }

  // Watchlist tab — a plain list of saved symbols (price · day change ·
  // verdict), each row opens research; the star removes it.
  if (activeTab === "watchlist") {
    const fmtPct = (v: number | null | undefined) =>
      v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
    return (
      <div className="researchScreen">
        <div className="researchHeader">
          <h1 className="researchTitle">Research</h1>
        </div>
        <ResearchTabs active={activeTab} onChange={changeTab} />
        {wlLoading && wlItems.length === 0 ? (
          <div className="researchLoadingState">
            <div className="researchSpinner" />
            <p className="researchLoadingText">Loading watchlist…</p>
          </div>
        ) : wlItems.length === 0 ? (
          <div style={{ padding: "32px 4px", color: "var(--muted)", fontSize: "0.86rem" }}>
            Your watchlist is empty. Tap the ☆ on any opportunity, research card, or
            symbol page to save it here.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 1, marginTop: 12 }}>
            {wlItems.map((it) => {
              const dc = it.day_change_pct;
              const dcColor = dc == null ? "var(--muted)" : dc >= 0 ? "var(--tone-good, #34d399)" : "var(--tone-bad, #f87171)";
              return (
                <div
                  key={it.symbol}
                  onClick={() => onOpenResearch(it.symbol)}
                  style={{
                    display: "flex", alignItems: "center", gap: 12,
                    padding: "12px 12px", cursor: "pointer", borderRadius: 8,
                    transition: "background 0.12s",
                  }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(255,255,255,0.03)")}
                  onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
                >
                  <button
                    onClick={(e) => { e.stopPropagation(); toggleWatch(it.symbol); }}
                    title="Remove from watchlist"
                    aria-label="Remove from watchlist"
                    style={{
                      background: "none", border: "none", cursor: "pointer", padding: 0,
                      fontSize: "1rem", lineHeight: 1, color: "var(--accent, #1A8FD4)", flexShrink: 0,
                    }}
                  >★</button>
                  <span style={{ fontWeight: 700, color: "var(--text)", minWidth: 64 }}>{it.symbol}</span>
                  <span style={{ flex: 1 }} />
                  {it.analyst_view && (
                    <span style={{
                      fontSize: "0.7rem", fontWeight: 700, letterSpacing: "0.03em",
                      color: it.analyst_view === "POSITIVE" ? "var(--tone-good, #34d399)"
                        : it.analyst_view === "NEGATIVE" ? "var(--tone-bad, #f87171)" : "var(--muted)",
                    }}>
                      {it.analyst_view === "POSITIVE" ? "Undervalued"
                        : it.analyst_view === "NEGATIVE" ? "Overvalued" : "Fair value"}
                    </span>
                  )}
                  <span style={{ minWidth: 88, textAlign: "right", color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
                    {it.price == null ? "—" : `$${it.price.toFixed(2)}`}
                  </span>
                  <span style={{ minWidth: 72, textAlign: "right", color: dcColor, fontVariantNumeric: "tabular-nums" }}>
                    {fmtPct(dc)}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  // Progressive: show search bar + message immediately while data loads
  if (loading && holdings.length === 0) return (
    <div className="researchScreen">
      <div className="researchHeader">
        <h1 className="researchTitle">Research</h1>
      </div>
      <ResearchTabs active={activeTab} onChange={changeTab} />
      <form onSubmit={handleSearch} className="researchSearchForm">
        <input
          type="text"
          className="researchSearchInput"
          placeholder="Search any stock or ETF..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
      </form>
      <div className="researchLoadingState">
        <div className="researchSpinner" />
        <p className="researchLoadingText">Loading research data...</p>
      </div>
    </div>
  );

  return (
    <div className="researchScreen">
      {/* ── Header: Coverage Counter ──────────────────────────── */}
      <div className="researchHeader">
        <h1 className="researchTitle">Research</h1>
        {refreshing && (
          <span className="researchCoverage">
            <span className="researchRefreshing">Updating...</span>
          </span>
        )}
      </div>

      <ResearchTabs active={activeTab} onChange={changeTab} />

      {/* ── Search Bar — hybrid: ticker lookup OR natural-language screen.
          Single ticker/company → type-ahead → opens research.
          A phrase with criteria ("large-cap quality value, P/E under 18")
          → runs the NL screener and renders results inline below. */}
      <div style={{ position: "relative" }}>
        <ResearchSearchBar
          onSelectSymbol={(ticker) => onOpenResearch(ticker)}
          onScreenResults={setScreenResult}
          onScreenLoading={setScreenLoading}
          presets={SCREEN_PRESETS}
        />
      </div>

      {/* ── Inline screener results ──────────────────────────────── */}
      {(screenLoading || screenResult) && (
        <div className="researchScreenResults" style={{ marginTop: 12, marginBottom: 8 }}>
          {screenLoading ? (
            <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
              Screening…
            </div>
          ) : screenResult && !screenResult.ok ? (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--tone-bad, #f87171)" }}>
                {screenResult.error || "Screen failed. Try rephrasing your criteria."}
              </span>
              <button className="researchSortBtn" onClick={() => setScreenResult(null)}>Clear</button>
            </div>
          ) : screenResult ? (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
                    {(screenResult.total_matches ?? screenResult.results?.length ?? 0)} matches
                  </span>
                  {(screenResult.filters_applied || []).map((f, i) => (
                    <span key={i} style={{ fontSize: "0.66rem", color: "var(--muted)", background: "rgba(255,255,255,0.05)",
                      borderRadius: 6, padding: "2px 7px", whiteSpace: "nowrap" }}>
                      {fmtFilterChip(f)}
                    </span>
                  ))}
                </div>
                <button className="researchSortBtn" onClick={() => setScreenResult(null)}>Clear</button>
              </div>
              {Array.isArray(screenResult.results) && screenResult.results.length > 0 ? (
                <ScreenerResultsTable
                  results={screenResult.results as any}
                  totalMatches={screenResult.total_matches}
                  onOpenResearch={(sym) => onOpenResearch(sym)}
                />
              ) : (
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "8px 0" }}>
                  No matches. Try broadening the criteria (e.g. relax the thresholds or drop a constraint).
                </div>
              )}
            </>
          ) : null}
        </div>
      )}

      {/* ── Usage (Starter only) ──────────────────────────────── */}
      {!isPro && usage && (
        <div className="researchUsageBar">
          <span>{usage.remaining} research slots remaining today</span>
          {usage.remaining <= 2 && (
            <a href="/settings" className="researchUpgradeLink">Upgrade to Pro →</a>
          )}
        </div>
      )}

      {/* ── Sort Bar ──────────────────────────────────────────── */}
      <div className="researchSortBar">
        <span className="researchSortLabel">Sort:</span>
        {(["verdict", "conviction", "sector", "recent"] as SortMode[]).map((m) => (
          <button
            key={m}
            className={`researchSortBtn ${sortMode === m ? "researchSortBtnActive" : ""}`}
            onClick={() => setSortMode(m)}
          >
            {m.charAt(0).toUpperCase() + m.slice(1)}
          </button>
        ))}
      </div>

      {/* ── Verdict-Grouped View ──────────────────────────────── */}
      {sortMode === "verdict" && verdictGroups && (
        <>
          {(["POSITIVE", "NEUTRAL", "NEGATIVE"] as const).map((v) => {
            const group = verdictGroups[v] || [];
            if (group.length === 0) return null;
            const label = v === "POSITIVE" ? "Undervalued" : v === "NEGATIVE" ? "Overvalued" : "Fair value";
            const dotClass = v === "POSITIVE" ? "researchDotGreen" : v === "NEGATIVE" ? "researchDotRed" : "researchDotYellow";
            return (
              <section key={v} className="researchGroup">
                <h2 className="researchGroupHeader">
                  <span className={`researchGroupDot ${dotClass}`} />
                  {label} <span className="researchGroupCount">({group.length})</span>
                </h2>
                <div className="researchCardGrid">
                  {group.map((h) => (
                    <ReportCard key={h.symbol} h={h} onOpenResearch={onOpenResearch} />
                  ))}
                </div>
              </section>
            );
          })}
        </>
      )}

      {/* ── Sector-Grouped View ───────────────────────────────── */}
      {sortMode === "sector" && sectorGroups && (
        <>
          {Object.entries(sectorGroups).map(([sector, group]) => (
            <section key={sector} className="researchGroup">
              <h2 className="researchGroupHeader">
                {sector} <span className="researchGroupCount">({group.length})</span>
              </h2>
              <div className="researchCardGrid">
                {group.map((h) => (
                  <ReportCard key={h.symbol} h={h} onOpenResearch={onOpenResearch} />
                ))}
              </div>
            </section>
          ))}
        </>
      )}

      {/* ── Flat View (conviction / recent) ───────────────────── */}
      {(sortMode === "conviction" || sortMode === "recent") && (
        <section className="researchGroup">
          <div className="researchCardGrid">
            {sorted.map((h) => (
              <ReportCard key={h.symbol} h={h} onOpenResearch={onOpenResearch} />
            ))}
          </div>
        </section>
      )}

      {/* ── Pending Analysis ──────────────────────────────────── */}
      {pending.length > 0 && (
        <section className="researchGroup">
          <h2 className="researchGroupHeader">
            <span className="researchGroupDot researchDotGray" />
            Pending analysis <span className="researchGroupCount">({pending.length})</span>
          </h2>
          <p className="researchPendingDesc">
            {analyzed.length > 0
              ? `${analyzed.length} of ${holdings.length} holdings analyzed. `
              : ""}Click a symbol to generate research now, or it will be analyzed in the next pipeline cycle.
          </p>
          <div className="researchPendingGrid">
            {pending.map((h) => (
              <button
                key={h.symbol}
                className="researchPendingPill"
                onClick={() => {
                  // Trigger on-demand research then open the card
                  analystResearch(h.symbol).catch(() => {});
                  onOpenResearch(h.symbol);
                }}
              >
                {h.symbol}
                {h.sector && <span className="researchPendingSector">{h.sector.split(" ")[0]}</span>}
              </button>
            ))}
          </div>
        </section>
      )}

      {/* ── Explore Next (unified deep + quant, with filters) ───────────────── */}
      {opps.length > 0 && (
        <section className="researchGroup">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 className="researchGroupHeader">
              <span className="researchGroupDot researchDotBlue" />
              Explore Next <span className="researchGroupCount">({filteredOpps.length})</span>
            </h2>
            {compareSet.size >= 2 && (
              <button
                onClick={() => setShowCompare(v => !v)}
                style={{
                  fontSize: "0.72rem", fontWeight: 600, color: "var(--accent, #1A8FD4)",
                  background: "rgba(51,136,204,0.1)", border: "1px solid rgba(51,136,204,0.25)",
                  borderRadius: 8, padding: "5px 12px", cursor: "pointer",
                }}
              >
                {showCompare ? "Hide comparison" : `Compare (${compareSet.size})`}
              </button>
            )}
          </div>
          <p className="researchPendingDesc">
            Deep-analyzed and quant-scored stocks worth investigating.{compareSet.size < 2 && opps.length >= 2 ? " Select 2-4 to compare." : ""}
          </p>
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
                isWatched={isWatched(o.symbol)}
                onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
              />
            ))}
          </div>
        </section>
      )}

      {/* Empty state */}
      {holdings.length === 0 && (
        <div className="researchEmpty">
          <p>Import your portfolio to see research for your holdings, or search for any stock above.</p>
        </div>
      )}
    </div>
  );
}

/* ── Report Preview Card ─────────────────────────────────────── */
function ReportCard({ h, onOpenResearch }: { h: EnrichedHolding; onOpenResearch: (s: string) => void }) {
  const view = h.analyst_view_raw;
  const thesis = h.thesis;
  const conviction = h.conviction;
  const upside = (h as any).upside_pct;

  return (
    <div className="researchReportCard" onClick={() => onOpenResearch(h.symbol)}>
      <div className="reportCardTop">
        <div>
          <span className="reportCardSymbol">{h.symbol}</span>
          <span className="reportCardIndustry">{h.industry || h.sector || ""}</span>
        </div>
        {view && (
          <span className={`holdingsVerdict ${verdictClass(view)}`}>
            {verdictLabel(view)}
          </span>
        )}
      </div>

      {thesis && (
        <p className="reportCardThesis">
          {thesis.length > 100 ? thesis.slice(0, 100) + "..." : thesis}
        </p>
      )}

      <div className="reportCardMeta">
        {conviction != null && conviction > 0 && (
          <span className="reportCardMetaItem">
            <span className="reportCardMetaLabel">Conv</span> {conviction}%
          </span>
        )}
        {upside != null && (
          <span className={`reportCardMetaItem ${upside >= 0 ? "positive" : "negative"}`}>
            {upside >= 0 ? "+" : ""}{(upside * 100).toFixed(0)}%
          </span>
        )}
        {h.current_weight != null && (
          <span className="reportCardMetaItem">
            {h.current_weight.toFixed(1)}% wt
          </span>
        )}
      </div>

      <span className="reportCardAction">View research →</span>
    </div>
  );
}
