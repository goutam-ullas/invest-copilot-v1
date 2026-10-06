"use client";

/**
 * UpdatesScreen — canonical Today's Updates surface (2026-05-18, C4).
 *
 * Replaces the buried renderInsights() inside AnalysisTerminal. Lives at
 * the #updates hash route, accessible from the new top-nav "Updates" tab
 * and from the mobile Pulse tab (which now navigates here rather than
 * opening the DailyBriefCard artifact).
 *
 * Layout (2026-06-14): morning brief → "Research worth a look" (channel-diverse)
 * → "What changed" (a high-urgency "Needs attention" lead, then the rest
 * grouped by category — Thesis & quality / Earnings & analyst / Filings &
 * events / Price & market / Portfolio & goals — replacing the old date
 * grouping). Rendered with the shared InsightCard. PostHog `updates_visited`
 * fires on mount with a route_source attribute.
 *
 * View tracking: an IntersectionObserver watches each card; when a card
 * crosses ≥50% visible for ≥800ms, we mark it viewed once (POST
 * /advisor/insights/{id}/view + decrement the unread badge optimistically).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getInsightsFeed,
  viewInsight,
  opportunities,
  type InsightFeedItem,
} from "@/lib/client";
import type { UnifiedOpportunity } from "@/lib/types";
import { trackEvent } from "@/providers/PostHogProvider";
import { getEntrySource } from "@/lib/useEntrySource";
import { InsightCard } from "@/components/insights/InsightCard";
import { ViewHeader } from "@/components/views/ViewHeader";
import { MorningBriefCard } from "@/components/brief/MorningBriefCard";
import { OpportunityCard } from "@/components/opportunities/OpportunityCard";
import { TodayOccasions } from "@/components/occasions/TodayOccasions";
import { DecisionRecord } from "@/components/insights/DecisionRecord";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { useChat } from "@/providers/ChatProvider";
import { useRedesign } from "@/lib/useRedesign";
import { ReviewToday } from "@/components/review/ReviewToday";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

// "What changed" organization (2026-06-14) — high-urgency items lead in a
// "Needs attention" tier; the rest group into importance-ordered categories
// (replaces the old today/yesterday/earlier date grouping).
const CATEGORY_ORDER = ["thesis", "earnings", "filings", "price", "portfolio"] as const;
type CategoryKey = (typeof CATEGORY_ORDER)[number];

const CATEGORY_LABELS: Record<CategoryKey, string> = {
  thesis: "Thesis & quality",
  earnings: "Earnings & analyst",
  filings: "Filings & events",
  price: "Price & market",
  portfolio: "Portfolio & goals",
};
// Lower-signal categories collapse by default to keep the surface scannable.
const CATEGORY_DEFAULT_OPEN: Record<CategoryKey, boolean> = {
  thesis: true, earnings: true, filings: true, price: false, portfolio: false,
};
const TYPE_CATEGORY: Record<string, CategoryKey> = {
  forensic_flag: "thesis", view_change: "thesis", conviction_change: "thesis",
  thesis_updated: "thesis", variant_perception_changed: "thesis", target_change: "thesis",
  earnings_beat_miss: "earnings", earnings_upcoming: "earnings", rating_change: "earnings",
  consensus_shifted: "earnings", estimate_revision: "earnings",
  filing_dropped: "filings", material_event: "filings", catalyst_window: "filings",
  insider_transaction: "filings", splits_corp_action: "filings",
  big_price_move: "price", fifty_two_week_extreme: "price", sector_move: "price",
  macro_regime_change: "price", market_context: "price", news_sentiment: "price",
  short_interest_change: "price",
  portfolio_milestone: "portfolio", concentration_drift: "portfolio", goal_behind: "portfolio",
  goal_on_track: "portfolio", goal_milestone_hit: "portfolio", action_reminder: "portfolio",
};
const categoryFor = (type: string): CategoryKey => TYPE_CATEGORY[type] || "price";
const isHigh = (u: string | null | undefined) => (u || "").toLowerCase() === "high";

// Ideas channel priority for the Today pick (mirrors backend _assign_channel order).
const CHANNEL_PRIORITY = ["highest_upside", "portfolio_fit", "contrarian", "goal_alignment"];

export function UpdatesScreen({ onOpenResearch }: Props) {
  const [items, setItems] = useState<InsightFeedItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshedAt, setRefreshedAt] = useState<number | null>(null);
  const [gated, setGated] = useState(false);
  const [totalCount, setTotalCount] = useState(0);
  const [expandedCats, setExpandedCats] = useState<Set<CategoryKey>>(
    () => new Set(CATEGORY_ORDER.filter((c) => CATEGORY_DEFAULT_OPEN[c])),
  );
  const [showAllNeeds, setShowAllNeeds] = useState(false);
  const [teaserIdeas, setTeaserIdeas] = useState<UnifiedOpportunity[]>([]);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewedRef = useRef<Set<number>>(new Set());
  const rd = useRedesign();

  // Ideas strip (moved from Portfolio, 2026-06-14). Watchlist + Ask-Dawo
  // wiring so the cards keep full parity; full ranked feed lives at #opportunities.
  const { isWatched, toggle: toggleWatch } = useWatchlist();
  const { sendMessage: _chatSend, toggleChatDrawer } = useChat();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    _chatSend(prompt, { screen: "updates" });
  }, [_chatSend, toggleChatDrawer]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getInsightsFeed({ sinceDays: 7, limit: 50 });
      setItems(res.items || []);
      setGated(!!res.gated);
      setTotalCount(res.count || 0);
      setRefreshedAt(Date.now());
    } catch (e) {
      // swallow — keep stale items if present
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    trackEvent("updates_visited", {
      route_source: "screen_mount",
      // Pull vs push attribution for monitoring-layer opens (2026-06-26).
      entry_source: getEntrySource(),
    });
    load();
  }, [load]);

  // Non-blocking: idea picks for the bottom-of-Today strip (full ranked
  // surface lives at #opportunities; this is the daily cross-discovery touchpoint).
  useEffect(() => {
    opportunities(10).then((d) => {
      if (d?.opportunities) setTeaserIdeas(d.opportunities as UnifiedOpportunity[]);
    }).catch(() => {});
  }, []);

  // IntersectionObserver: mark each card viewed once it's ≥50% visible
  // for ≥800ms. Coalesce per-card so we never fire twice for the same id.
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const root = containerRef.current;
    if (!root) return;
    const dwellTimers = new Map<number, ReturnType<typeof setTimeout>>();
    const obs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const id = Number((entry.target as HTMLElement).dataset.insightId || "0");
          if (!id) continue;
          if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
            if (viewedRef.current.has(id)) continue;
            // Start dwell timer; mark viewed only if still visible after
            // 800ms (avoids capturing fast-scroll noise).
            if (!dwellTimers.has(id)) {
              const t = setTimeout(() => {
                if (viewedRef.current.has(id)) return;
                viewedRef.current.add(id);
                viewInsight(id).catch(() => {});
                // Notify the rest of the app so the unread badge can
                // decrement optimistically.
                try {
                  window.dispatchEvent(new CustomEvent("dawo:insight-viewed", { detail: { id } }));
                } catch { /* ignore */ }
              }, 800);
              dwellTimers.set(id, t);
            }
          } else {
            const t = dwellTimers.get(id);
            if (t) {
              clearTimeout(t);
              dwellTimers.delete(id);
            }
          }
        }
      },
      { root: null, threshold: [0, 0.5, 1] },
    );
    const cards = root.querySelectorAll("[data-insight-id]");
    cards.forEach((el) => obs.observe(el));
    return () => {
      obs.disconnect();
      dwellTimers.forEach((t) => clearTimeout(t));
    };
  }, [items]);

  // High-urgency items lead ("Needs attention"); the rest bucket by category.
  // Newest-first within each group.
  const { needsAttention, byCategory } = useMemo(() => {
    const byTime = [...items].sort(
      (a, b) => new Date(b.created_at || b.insight_date).getTime() - new Date(a.created_at || a.insight_date).getTime(),
    );
    const needs: InsightFeedItem[] = [];
    const cats: Record<CategoryKey, InsightFeedItem[]> = { thesis: [], earnings: [], filings: [], price: [], portfolio: [] };
    for (const item of byTime) {
      if (isHigh(item.urgency)) needs.push(item);
      else cats[categoryFor(item.type)].push(item);
    }
    return { needsAttention: needs, byCategory: cats };
  }, [items]);

  const toggleCat = useCallback((c: CategoryKey) => {
    setExpandedCats((prev) => {
      const next = new Set(prev);
      if (next.has(c)) next.delete(c); else next.add(c);
      return next;
    });
  }, []);

  const onDismissed = useCallback((id: number) => {
    setItems((prev) => prev.filter((i) => i.id !== id));
  }, []);

  return (
    <>
      {/* Shared sticky header — title + date, refresh in the actions slot.
          Full-width (outside the centered content) so its divider aligns
          with the left panel's line, like every other view. */}
      <ViewHeader
        title="Daily brief"
        subtitle="What changed, what matters, and what deserves a look."
        actions={
          <button
            onClick={() => { trackEvent("updates_refreshed", {}); load(); }}
            disabled={loading}
            aria-label="Refresh updates"
            title={refreshedAt ? `Last refreshed ${new Date(refreshedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : "Refresh"}
            style={{
              background: "transparent",
              border: "1px solid var(--border)",
              borderRadius: 6,
              color: "var(--text-2)",
              width: 28, height: 28, padding: 0,
              display: "inline-flex", alignItems: "center", justifyContent: "center",
              cursor: loading ? "default" : "pointer",
              opacity: loading ? 0.5 : 1,
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden style={{ animation: loading ? "dawoSpin 0.9s linear infinite" : "none" }}>
              <polyline points="23 4 23 10 17 10" /><polyline points="1 20 1 14 7 14" />
              <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
            </svg>
          </button>
        }
      />
    <div ref={containerRef} style={{ maxWidth: 720, margin: "0 auto", padding: "10px 0 60px" }}>
      <ReviewToday />
      {/* The calm answer first. This screen's job is subtraction, and its best
          outcome is "nothing" — so the verdict on whether anything actually
          touches this person's money goes above the feed, with the list of what
          was checked beside it. An all-clear nobody can audit is not comfort,
          it is a claim. */}
      {/* Occasions lead. At most three, held names only, dollar-ranked — the
          two or three things on this user's money that actually changed.
          Everything below is context for a reader who wants it; this is the
          part the product is measured on, so it goes first and nothing is
          allowed above it.

          When there are none it says so plainly rather than rendering an empty
          slot: the advisor who does not call is doing their job. */}
      <TodayOccasions
        onOpen={(sym) => onOpenResearch(sym)}
        onAsk={(sym, prompt) => {
          // `sendMessage` is the app's own ask-Dawo path and surfaces the
          // panel itself. Toggling the drawer here would CLOSE it for a user
          // who already had it open — a toggle is not a setter.
          try {
            _chatSend?.(prompt);
          } catch {
            onOpenResearch(sym);
          }
        }}
      />

      {/* TodayCheckBanner is GONE from here: its policy-drift checks are now a
          source inside the merged triage surface above, and its audit — "an
          all-clear must name what it checked" — became that surface's. Two
          engines answering the same question in two boxes was the problem.

          OpenQuestionsBlock is RETIRED. It asked for the same act as the
          occasion card, the decision record and the morning brief's nudge —
          four phrasings of "write down what you think" on one screen. The
          occasion card is the one that survives.

          The record moved below, into the disclosure, because it is a thing
          you consult rather than a thing that needs you today. */}

      {/* Everything else that changed. Closed by default: volume is what
          destroys the licence to interrupt, and a surface whose job is
          subtraction cannot lead with a digest. */}
      <details
        style={{
          border: "1px solid var(--border)", background: "var(--card)",
          borderRadius: 12, marginBottom: 16,
        }}
      >
        <summary
          style={{
            padding: "13px 18px", cursor: "pointer", fontSize: 13.5,
            color: "var(--text-2)", listStyle: "none",
          }}
        >
          Everything else that changed
          {items.length ? (
            <span style={{ color: "var(--muted)" }}> · {items.length}</span>
          ) : null}
        </summary>
        <div style={{ padding: "0 18px 16px" }}>
          <DecisionRecord onOpenSymbol={onOpenResearch} />
          <MorningBriefCard
            onOpenSymbol={onOpenResearch}
            updatesCount={items.length}
            onNavigate={(screen) => {
              if (screen.startsWith("symbol/")) onOpenResearch(screen.replace("symbol/", ""));
              else window.location.hash = screen;
            }}
          />

      {gated && (
        <div
          role="note"
          style={{
            margin: "0 0 14px",
            padding: "10px 14px",
            background: "rgba(26,143,212,0.06)",
            border: "1px solid rgba(26,143,212,0.18)",
            borderRadius: 8,
            fontSize: "0.78rem",
            color: "var(--muted)",
          }}
        >
          Some updates are gated behind Pro.{" "}
          <a href="/pricing" style={{ color: "var(--accent, #1A8FD4)", textDecoration: "none", fontWeight: 600 }}>
            See plans →
          </a>
        </div>
      )}

      {!loading && items.length === 0 && (
        <div
          role="status"
          style={{
            marginTop: 14, paddingTop: 14,
            borderTop: "1px solid var(--border-soft, var(--border))",
            fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5,
          }}
        >
          Nothing new on your holdings today — earnings, ratings, filings and big
          moves show up here as they happen.{" "}
          <a href="#analysis" style={{ color: "var(--accent, #1A8FD4)", textDecoration: "none", fontWeight: 600 }}>
            Portfolio diagnostics →
          </a>
        </div>
      )}

      {/* Research worth a look — promoted ABOVE "What changed" (2026-06-14):
          research candidates are half the daily purpose. Channel-diverse pick — the
          top overall + the top of each other channel — so you see a variety of
          why-now, not one flavour. Full ranked feed lives at #opportunities. */}
      {(() => {
        const positive = teaserIdeas.filter((i) => !i.held && (i.view || "").toUpperCase() === "POSITIVE");
        if (positive.length === 0) return null;
        const byScore = [...positive].sort((a, b) => (b.opportunity_score ?? 0) - (a.opportunity_score ?? 0));
        const topByChannel = new Map<string, UnifiedOpportunity>();
        for (const o of byScore) {
          const ch = o.channel || "highest_upside";
          if (!topByChannel.has(ch)) topByChannel.set(ch, o);
        }
        const picks: UnifiedOpportunity[] = [];
        const seen = new Set<string>();
        const add = (o?: UnifiedOpportunity) => {
          if (o && !seen.has(o.symbol) && picks.length < 6) { seen.add(o.symbol); picks.push(o); }
        };
        add(byScore[0]);                                       // keep the top opportunity
        for (const ch of [...CHANNEL_PRIORITY, ...topByChannel.keys()]) add(topByChannel.get(ch)); // + each other channel's best
        for (const o of byScore) add(o);                       // fill to ~4-5 if channels are sparse
        if (picks.length === 0) return null;
        return (
          <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
            <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 8 }}>
              <span className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)" }}>
                Research worth a look
              </span>
              <button
                onClick={() => { window.location.hash = "opportunities"; }}
                style={{ background: "none", border: "none", color: "var(--accent, #1A8FD4)", fontSize: "0.74rem", fontWeight: 600, cursor: "pointer", padding: 0 }}
              >
                See all →
              </button>
            </div>
            <div className="researchCardGrid" style={{ gap: 12 }}>
              {picks.map((o) => (
                <OpportunityCard
                  key={o.symbol}
                  opportunity={o}
                  onOpenResearch={onOpenResearch}
                  isWatched={isWatched(o.symbol)}
                  onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
                  onAskDawo={askDawo}
                />
              ))}
            </div>
          </div>
        );
      })()}

      {/* What changed — high-urgency "Needs attention" first, then the rest
          grouped by category (importance-ordered; lower two collapsed). */}
      {items.length > 0 && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <div className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 4 }}>
            What changed
          </div>

          {needsAttention.length > 0 && (
            <section style={{ marginBottom: 10 }}>
              <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.04em", color: "var(--tone-bad)", textTransform: "uppercase", margin: "6px 0 2px", paddingLeft: 4 }}>
                Needs attention<span className="rd-num" style={{ marginLeft: 6, fontWeight: 500, opacity: 0.7 }}>· {needsAttention.length}</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column" }}>
                {(showAllNeeds ? needsAttention : needsAttention.slice(0, 5)).map((insight, idx) => (
                  <InsightCard key={insight.id} insight={insight} positionInFeed={idx} isFirstInGroup={idx === 0} onOpenResearch={onOpenResearch} onDismissed={onDismissed} />
                ))}
              </div>
              {needsAttention.length > 5 && (
                <button onClick={() => setShowAllNeeds((v) => !v)} style={{ padding: "5px 0 0 14px", fontSize: "0.74rem", color: "var(--muted)", background: "none", border: "none", cursor: "pointer", fontFamily: "inherit" }}>
                  {showAllNeeds ? "Show fewer ▴" : `+${needsAttention.length - 5} more ›`}
                </button>
              )}
            </section>
          )}

          {CATEGORY_ORDER.map((cat) => {
            const group = byCategory[cat];
            if (group.length === 0) return null;
            const open = expandedCats.has(cat);
            return (
              <section key={cat} style={{ marginBottom: 10 }}>
                <button
                  className="rd-sechead"
                  onClick={() => toggleCat(cat)}
                  style={{ fontSize: "0.62rem", fontWeight: 600, letterSpacing: "0.04em", color: "var(--muted)", opacity: 0.8, margin: "8px 0 2px", paddingLeft: 4, textTransform: "uppercase", background: "none", border: "none", cursor: "pointer", display: "block", textAlign: "left", fontFamily: "inherit" }}
                >
                  {CATEGORY_LABELS[cat]}<span className="rd-num" style={{ marginLeft: 6, fontWeight: 500, opacity: 0.6 }}>· {group.length} {open ? "▴" : "›"}</span>
                </button>
                {open && (
                  <div style={{ display: "flex", flexDirection: "column" }}>
                    {group.map((insight, idx) => (
                      <InsightCard key={insight.id} insight={insight} positionInFeed={idx} isFirstInGroup={idx === 0} onOpenResearch={onOpenResearch} onDismissed={onDismissed} />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
        </div>
      </details>
    </div>
    </>
  );
}
