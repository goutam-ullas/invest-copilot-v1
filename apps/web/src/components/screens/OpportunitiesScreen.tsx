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
import { opportunities, watchlistGet, getMarketRead } from "@/lib/client";
import type { MarketRead } from "@/lib/client";
import { MarketReadCard } from "@/components/screens/MarketReadCard";
import type { UnifiedOpportunity, OpportunitiesResponse, WatchlistItem } from "@/lib/types";
import { IpoPanel } from "@/components/opportunities/IpoPanel";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { useChat } from "@/providers/ChatProvider";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { OpportunityFilters, filterAndSortOpportunities } from "@/components/opportunities/OpportunityFilters";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { SectionNav } from "@/components/nav/SectionNav";
import { VIEW_TITLES } from "@/components/views/viewTitles";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { CompareTable } from "@/components/shared/CompareTable";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";
import { SectorScorecard } from "@/components/sectors/SectorScorecard";
import { SectorDetailPage } from "@/components/sectors/SectorDetailPage";
import { ThemesSection } from "@/components/themes/ThemesSection";
import { fmtFilterChip, SCREEN_PRESETS } from "@/lib/screenerFilters";

export type OppView = "ideas" | "themes" | "saved" | "sectors" | "macro" | "ipo";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  // Deep-link landing (legacy #research/watchlist → saved, #research/macro → macro).
  initialView?: OppView;
  // Mobile: each segment is its own drawer menu item, so the in-view segment
  // tab row is hidden and the active segment is driven by `initialView`.
  hideTabs?: boolean;
};

export function OpportunitiesScreen({ onOpenResearch, initialView = "ideas", hideTabs = false }: Props) {
  const { sendMessage: _chatSend, toggleChatDrawer } = useChat();
  const { isHighlighted: panelHighlighted, pinnedResult, lastNavigate, consumeNavigate } = usePanelCommand();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    _chatSend(prompt, { screen: "opportunities" });
  }, [_chatSend, toggleChatDrawer]);

  // Panel sketchboard: chat can navigate to a specific view (e.g., sectors)
  useEffect(() => {
    if (!lastNavigate || lastNavigate.screen !== "opportunities") return;
    consumeNavigate();
    const section = (lastNavigate as any).section;
    if (section === "sectors") setView("sectors");
    else if (section === "themes") setView("themes");
    else if (section === "saved") setView("saved");
    else if (section === "macro") setView("macro");
    else if (section === "ipo") setView("ipo");
    else if (section === "ideas") setView("ideas");
  }, [lastNavigate, consumeNavigate]);
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [meta, setMeta] = useState<OpportunitiesResponse["meta"]>({});
  // C1.4 — the server trims the feed + sets `gated` for Starter; surface it as
  // an inline upgrade nudge (show-don't-hide) instead of silently ignoring it.
  const [feedGated, setFeedGated] = useState(false);
  const [loading, setLoading] = useState(true);

  // Ideas · Saved · Market backdrop — one segmented view. Saved + Market
  // backdrop were absorbed from the retired Research tab.
  const [view, setView] = useState<OppView>(initialView);
  // Re-sync the active segment when the parent changes initialView — mobile
  // navigates between Ideas / Saved / IPOs / Sectors / Market backdrop via the
  // drawer (one persisted screen, no in-view tabs). On desktop initialView is
  // constant, so this is a no-op and never overrides a manual tab click.
  useEffect(() => { setView(initialView); }, [initialView]);
  const [wlItems, setWlItems] = useState<WatchlistItem[]>([]);
  const [wlLoading, setWlLoading] = useState(false);
  const [marketRead, setMarketRead] = useState<MarketRead | null>(null);

  // NL screener (search bar) state
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);

  // Panel sketchboard: when chat runs a screen tool, show results here
  useEffect(() => {
    if (pinnedResult?.tool === "natural_language_screen" && pinnedResult.result) {
      setScreenResult(pinnedResult.result);
    }
  }, [pinnedResult]);

  // Filters (default sort by upside — the "biggest potential first" instinct)
  const [oppChannel, setOppChannel] = useState<string>("all");
  const [oppSort, setOppSort] = useState<string>("upside");
  const [oppSector, setOppSector] = useState<string>("all");

  // Sector detail drill-down
  const [selectedSector, setSelectedSector] = useState<string | null>(null);

  // Compare mode
  const [compareSet, setCompareSet] = useState<Set<string>>(new Set());
  const [showCompare, setShowCompare] = useState(false);
  const { isWatched, toggle: toggleWatch, watched } = useWatchlist();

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
    () => filterAndSortOpportunities(opps, oppChannel as any, oppSort as any, oppSector),
    [opps, oppChannel, oppSort, oppSector]
  );

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r) => {
        if (cancelled) return;
        setOpps((r?.opportunities || []) as UnifiedOpportunity[]);
        setMeta(r?.meta || {});
        setFeedGated(!!r?.gated);
      })
      .catch(() => { if (!cancelled) setOpps([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  // B2 — the Top-Down Orchestrator's market read, shown atop the Market
  // backdrop tab. Loads only when that tab is active. Ships dark (the endpoint
  // returns ok:false until the agent has run), so the card just doesn't render.
  useEffect(() => {
    if (view !== "macro") return;
    let cancelled = false;
    getMarketRead()
      .then((r) => { if (!cancelled && r?.ok && r.read) setMarketRead(r.read); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [view]);

  // Enriched watchlist (price · day-change · verdict) — loaded only when the
  // Saved view is open; re-fetches when the shared watched set changes.
  useEffect(() => {
    if (view !== "saved") return;
    let cancelled = false;
    setWlLoading(true);
    watchlistGet()
      .then((r) => { if (!cancelled) setWlItems(r?.items || []); })
      .catch(() => { if (!cancelled) setWlItems([]); })
      .finally(() => { if (!cancelled) setWlLoading(false); });
    return () => { cancelled = true; };
  }, [view, watched]);

  return (
    /* Left-aligned with the shared inset, like the other three. It had no
       horizontal padding at all AND `margin: 0 auto`, so its header started at
       the container edge on a narrow screen and drifted further right as the
       window grew — the only one of the four that moved with viewport width. */
    <div
      className="opportunitiesScreenRoot"
      /* Horizontal gutter comes from `.opportunitiesScreenRoot`, which reads
         `--view-inset` — an inline value here would beat the class and silently
         undo the responsive tightening. */
      style={{ paddingBottom: 48, maxWidth: 1280 }}
    >
      {/* The sections sit ABOVE the search box now, and use the same control
          Portfolio and Plan use — title on the left, numbered items beside it.
          They were a row of pills underneath, which made this the one tab whose
          navigation looked like nothing else in the product.

          Nothing here is gated: these are alternatives you pick between, not
          steps you work through, so every one is always reachable. */}
      {!hideTabs && (
        <div style={{ marginTop: 8 }}>
          <SectionNav
            title={VIEW_TITLES.ideas}
            active={view}
            onSelect={(v) => setView(v as OppView)}
            items={[
              { key: "ideas" as OppView, label: "Stocks", hint: "A company you arrived with" },
              { key: "themes" as OppView, label: "Themes", hint: "GLP-1, AI, nuclear — is it real, and do you already own it?" },
              { key: "ipo" as OppView, label: "IPOs", hint: "A listing you heard about" },
              { key: "saved" as OppView, label: "Saved", hint: "Things you kept to come back to" },
              { key: "macro" as OppView, label: "The market", hint: "What the backdrop is doing" },
            ]}
          />
        </div>
      )}

      {/* Search/research a ticker OR describe a screen — the prominent top entry. */}
      <div style={{ position: "relative", marginTop: 12, marginBottom: 4 }}>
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
                  <span className="rd-num" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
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


      {/* ── Saved (watchlist) ────────────────────────────────────── */}
      {view === "saved" &&
        (wlLoading && wlItems.length === 0 ? (
          <div style={{ padding: "24px 4px", color: "var(--muted)", fontSize: "0.85rem" }}>Loading saved…</div>
        ) : wlItems.length === 0 ? (
          <div style={{ padding: "32px 4px", color: "var(--muted)", fontSize: "0.86rem" }}>
            Nothing saved yet. Tap the ☆ on any idea or symbol page to save it here.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 1, marginTop: 12 }}>
            {wlItems.map((it) => (
              <SavedRow key={it.symbol} it={it} onOpen={onOpenResearch} onRemove={toggleWatch} />
            ))}
          </div>
        ))}

      {/* ── Sectors (sector research scorecard or detail page) ──── */}
      {view === "sectors" && (
        <div style={{ marginTop: 12 }}>
          {selectedSector ? (
            <SectorDetailPage
              sector={selectedSector}
              onBack={() => setSelectedSector(null)}
              onOpenResearch={onOpenResearch}
            />
          ) : (
            <SectorScorecard onSelectSector={(s) => setSelectedSector(s)} />
          )}
        </div>
      )}

      {/* ── Themes (comprehension discovery — research-not-advice) ── */}
      {view === "themes" && <ThemesSection onOpenResearch={onOpenResearch} />}

      {/* ── Market backdrop (macro) ──────────────────────────────── */}
      {view === "macro" && (
        <div style={{ marginTop: 12 }}>
          {marketRead && (
            <MarketReadCard read={marketRead} onAskDawo={askDawo} onOpenSymbol={onOpenResearch} />
          )}
          <MacroResearchPanel />
        </div>
      )}

      {/* ── IPOs ────────────────────────────────────────────────── */}
      {view === "ipo" && (
        <div style={{ marginTop: 12 }}>
          <IpoPanel onOpenResearch={(sym) => onOpenResearch(sym)} onAskDawo={askDawo} />
        </div>
      )}

      {/* ── Ideas feed (filters + compare + grid) ────────────────── */}
      {view === "ideas" && (opps.length > 0 ? (
        <section style={{ marginTop: 12 }}>
          {feedGated && (
            <div style={{
              marginBottom: 10, padding: "9px 13px", borderRadius: 8,
              background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
              fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.5,
              display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap",
            }}>
              <span>You&apos;re seeing a preview of Dawo&apos;s research. Pro unlocks the full ranked feed with unlimited depth.</span>
              <a href="#settings/billing" style={{ fontWeight: 600, color: "var(--accent-text, var(--accent))", whiteSpace: "nowrap" }}>
                See Pro →
              </a>
            </div>
          )}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <h2 className="rd-display" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", margin: 0 }}>
              Ideas <span className="rd-num" style={{ color: "var(--muted)", fontWeight: 500 }}>({filteredOpps.length})</span>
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
                onAskDawo={askDawo}
                highlighted={panelHighlighted("opportunity_card", o.symbol)}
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
      ))}
    </div>
  );
}


function SavedRow({ it, onOpen, onRemove }: {
  it: WatchlistItem;
  onOpen: (sym: string) => void;
  onRemove: (sym: string) => void;
}) {
  const dc = it.day_change_pct;
  const dcColor = dc == null ? "var(--muted)" : dc >= 0 ? "var(--tone-good, #34d399)" : "var(--tone-bad, #f87171)";
  const fmtPct = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`);
  return (
    <div
      onClick={() => onOpen(it.symbol)}
      style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px",
        cursor: "pointer", borderRadius: 8, transition: "background 0.12s" }}
      onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-inset)")}
      onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
    >
      <button
        onClick={(e) => { e.stopPropagation(); onRemove(it.symbol); }}
        title="Remove from saved" aria-label="Remove from saved"
        style={{ background: "none", border: "none", cursor: "pointer", padding: 0,
          fontSize: "1rem", lineHeight: 1, color: "var(--accent, #1A8FD4)", flexShrink: 0 }}
      >★</button>
      <span className="rd-display" style={{ fontWeight: 700, color: "var(--text)", minWidth: 64 }}>{it.symbol}</span>
      <span style={{ flex: 1 }} />
      {it.analyst_view && (
        <span style={{ fontSize: "0.7rem", fontWeight: 700, letterSpacing: "0.03em",
          color: it.analyst_view === "POSITIVE" ? "var(--tone-good, #34d399)"
            : it.analyst_view === "NEGATIVE" ? "var(--tone-bad, #f87171)" : "var(--muted)" }}>
          {it.analyst_view === "POSITIVE" ? "Undervalued"
            : it.analyst_view === "NEGATIVE" ? "Overvalued" : "Fair value"}
        </span>
      )}
      <span className="rd-num" style={{ minWidth: 88, textAlign: "right", color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
        {it.price == null ? "—" : `$${it.price.toFixed(2)}`}
      </span>
      <span className="rd-num" style={{ minWidth: 72, textAlign: "right", color: dcColor, fontVariantNumeric: "tabular-nums" }}>
        {fmtPct(dc)}
      </span>
    </div>
  );
}

const clearBtn: React.CSSProperties = {
  fontSize: "0.72rem", color: "var(--muted)", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 8, padding: "4px 10px", cursor: "pointer",
};
