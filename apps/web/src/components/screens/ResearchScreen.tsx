"use client";

import { useEffect, useState, useMemo } from "react";
import { portfolioEnrichedHoldings, portfolioEnrichedHoldingsSWR, portfolioStrategy, getAdvisorUsage, analystResearch } from "@/lib/client";
import type { EnrichedHolding } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  onOpenResearch: (symbol: string) => void;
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

  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [opportunities, setOpportunities] = useState<any[]>([]);
  const [usage, setUsage] = useState<{ used: number; limit: number; remaining: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [sortMode, setSortMode] = useState<SortMode>("verdict");
  const [searchQuery, setSearchQuery] = useState("");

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

    // Strategy with retry — opportunities depend on this completing
    const loadStrategy = (attempt = 1) => {
      portfolioStrategy().then(r => {
        if (cancelled) return;
        const trades = r?.trades || [];
        setOpportunities(trades.filter((t: any) => t.action === "BUY NEW"));
      }).catch(() => {
        // Retry once after timeout (strategy is slow on first compute)
        if (!cancelled && attempt < 2) {
          setTimeout(() => loadStrategy(attempt + 1), 3000);
        }
      });
    };
    loadStrategy();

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

  // Progressive: show search bar + message immediately while data loads
  if (loading && holdings.length === 0) return (
    <div className="researchScreen">
      <div className="researchHeader">
        <h1 className="researchTitle">Research</h1>
      </div>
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

  const analyzedCount = analyzed.length;

  return (
    <div className="researchScreen">
      {/* ── Header: Coverage Counter ──────────────────────────── */}
      <div className="researchHeader">
        <h1 className="researchTitle">Research</h1>
        <span className="researchCoverage">
          {analyzedCount}/{holdings.length} analyzed
          {refreshing && <span className="researchRefreshing">Updating...</span>}
          {isPro ? (
            <span className="researchCoveragePro"> · Unlimited</span>
          ) : (
            <span className="researchCoveragePro" style={{ opacity: 0.7 }}>
              {" · "}<a href="/pricing" style={{ color: "var(--accent)", textDecoration: "none", fontSize: "inherit" }}>Upgrade for coverage slots</a>
            </span>
          )}
        </span>
      </div>

      {/* ── Search Bar ────────────────────────────────────────── */}
      <form onSubmit={handleSearch} className="researchSearchForm">
        <svg className="researchSearchIcon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>
        </svg>
        <input
          type="text"
          className="researchSearchInput"
          placeholder="Research any stock or ETF..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        {searchQuery.trim() && (
          <button type="submit" className="researchSearchBtn">
            Research →
          </button>
        )}
      </form>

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
            Click a symbol to generate research now, or it will be analyzed in the next pipeline cycle.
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

      {/* ── Opportunities from Strategy ───────────────────────── */}
      {opportunities.length > 0 && (
        <section className="researchGroup">
          <h2 className="researchGroupHeader">
            <span className="researchGroupDot researchDotBlue" />
            Opportunities <span className="researchGroupCount">({opportunities.length})</span>
          </h2>
          <p className="researchPendingDesc">
            Stocks from Dawo&apos;s strategy to fill gaps in your portfolio. Research before deciding.
          </p>
          <div className="researchCardGrid">
            {opportunities.map((t: any) => (
              <div key={t.symbol} className="researchReportCard researchReportCardOpp" onClick={() => onOpenResearch(t.symbol)}>
                <div className="reportCardTop">
                  <span className="reportCardSymbol">{t.symbol}</span>
                  <span className="holdingsVerdict verdictAlternative">Opportunity</span>
                </div>
                <p className="reportCardThesis">
                  {(t.reason || "").replace("fills_", "Fills ").replace("_gap", " gap").replace(/_/g, " ")}
                </p>
                <div className="reportCardMeta">
                  {t.dollar_amount > 0 && (
                    <span className="reportCardMetaItem">Suggested: ${t.dollar_amount.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  )}
                </div>
                <span className="reportCardAction">Research →</span>
              </div>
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
