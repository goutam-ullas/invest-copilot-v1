"use client";

/**
 * UpdatesScreen — canonical Today's Updates surface (2026-05-18, C4).
 *
 * Replaces the buried renderInsights() inside AnalysisTerminal. Lives at
 * the #updates hash route, accessible from the new top-nav "Updates" tab
 * and from the mobile Pulse tab (which now navigates here rather than
 * opening the DailyBriefCard artifact).
 *
 * Layout: three grouped sections (Today / Yesterday / Earlier this week)
 * rendered with the shared InsightCard. Last-refreshed timestamp + manual
 * refresh button at the top. PostHog `updates_visited` event fires on
 * mount with a route_source attribute.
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
import { InsightCard } from "@/components/insights/InsightCard";
import { MorningBriefCard } from "@/components/brief/MorningBriefCard";
import { OpportunityCard } from "@/components/opportunities/OpportunityCard";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { useChat } from "@/providers/ChatProvider";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

type GroupKey = "today" | "yesterday" | "earlier";

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

function yesterdayISO(): string {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  return d.toISOString().slice(0, 10);
}

function groupForDate(insightDate: string): GroupKey {
  const today = todayISO();
  const yesterday = yesterdayISO();
  if (insightDate === today) return "today";
  if (insightDate === yesterday) return "yesterday";
  return "earlier";
}

const GROUP_LABELS: Record<GroupKey, string> = {
  today: "Today",
  yesterday: "Yesterday",
  earlier: "Earlier this week",
};

export function UpdatesScreen({ onOpenResearch }: Props) {
  const [items, setItems] = useState<InsightFeedItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshedAt, setRefreshedAt] = useState<number | null>(null);
  const [gated, setGated] = useState(false);
  const [totalCount, setTotalCount] = useState(0);
  const [showEarlier, setShowEarlier] = useState(false);
  const [teaserIdeas, setTeaserIdeas] = useState<UnifiedOpportunity[]>([]);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewedRef = useRef<Set<number>>(new Set());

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
    trackEvent("updates_visited", { route_source: "screen_mount" });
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

  const grouped = useMemo(() => {
    const g: Record<GroupKey, InsightFeedItem[]> = { today: [], yesterday: [], earlier: [] };
    for (const item of items) {
      const key = groupForDate(item.insight_date);
      g[key].push(item);
    }
    return g;
  }, [items]);

  const onDismissed = useCallback((id: number) => {
    setItems((prev) => prev.filter((i) => i.id !== id));
  }, []);

  return (
    <div ref={containerRef} style={{ maxWidth: 720, margin: "0 auto", padding: "10px 0 60px" }}>
      <header style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 12 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
          <h1 style={{ fontSize: "1.05rem", fontWeight: 700, margin: 0, color: "var(--text)" }}>Today</h1>
          <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
            {new Date().toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}
          </span>
        </div>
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
      </header>

      {/* The daily morning brief leads the surface — thesis health,
          calendar, and the one suggested action. De-gamified (no streak,
          no price-first chrome). The insights feed below is "what changed". */}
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

      {items.length > 0 && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <div style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 4 }}>
            What changed
          </div>
          {(["today", "yesterday", "earlier"] as GroupKey[]).map((key) => {
            const group = grouped[key];
            if (group.length === 0) return null;
            // "Earlier this week" is collapsed by default — keeps the surface
            // scannable; recent (today/yesterday) activity stays visible.
            const collapsible = key === "earlier";
            const open = !collapsible || showEarlier;
            const labelStyle: React.CSSProperties = {
              fontSize: "0.62rem", fontWeight: 600, letterSpacing: "0.04em",
              color: "var(--muted)", opacity: 0.7, margin: "8px 0 2px", paddingLeft: 4,
            };
            return (
              <section key={key} style={{ marginBottom: 10 }}>
                {collapsible ? (
                  <button
                    onClick={() => setShowEarlier((v) => !v)}
                    style={{ ...labelStyle, textTransform: "uppercase", background: "none", border: "none", cursor: "pointer", display: "block", textAlign: "left", fontFamily: "inherit" }}
                  >
                    {GROUP_LABELS[key]}<span style={{ marginLeft: 6, fontWeight: 500, opacity: 0.6 }}>· {group.length} {showEarlier ? "▴" : "›"}</span>
                  </button>
                ) : (
                  <div style={labelStyle}>
                    {GROUP_LABELS[key]}<span style={{ marginLeft: 6, fontWeight: 500, opacity: 0.6 }}>· {group.length}</span>
                  </div>
                )}
                {/* Feed-style stack: rows share a top divider, no inter-card gap */}
                {open && (
                  <div style={{ display: "flex", flexDirection: "column" }}>
                    {group.map((insight, idx) => (
                      <InsightCard
                        key={insight.id}
                        insight={insight}
                        positionInFeed={idx}
                        isFirstInGroup={idx === 0}
                        onOpenResearch={onOpenResearch}
                        onDismissed={onDismissed}
                      />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}

      {/* Ideas worth a look — moved from Portfolio (2026-06-14). Daily
          cross-discovery touchpoint; the full ranked feed lives at
          #opportunities. Bottom of Today: your-world content leads, ideas follow. */}
      {(() => {
        const picks = teaserIdeas
          .filter((i) => !i.held && (i.view || "").toUpperCase() === "POSITIVE")
          .sort((a, b) => (b.opportunity_score ?? 0) - (a.opportunity_score ?? 0))
          .slice(0, 4);
        if (picks.length === 0) return null;
        return (
          <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
            <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 8 }}>
              <span style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)" }}>
                Ideas worth a look
              </span>
              <button
                onClick={() => { window.location.hash = "opportunities"; }}
                style={{ background: "none", border: "none", color: "var(--accent, #1A8FD4)", fontSize: "0.74rem", fontWeight: 600, cursor: "pointer", padding: 0 }}
              >
                See all →
              </button>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))", gap: 12 }}>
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
    </div>
  );
}
