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
  type InsightFeedItem,
} from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import { InsightCard } from "@/components/insights/InsightCard";
import { MorningBriefCard } from "@/components/brief/MorningBriefCard";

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
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewedRef = useRef<Set<number>>(new Set());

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
    <div ref={containerRef} style={{ maxWidth: 760, margin: "0 auto", padding: "12px 0 60px" }}>
      <header style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 16 }}>
        <div>
          <h1 style={{ fontSize: "1.4rem", fontWeight: 700, margin: 0, color: "var(--text)" }}>
            Today&apos;s updates
          </h1>
          <div style={{ marginTop: 4, fontSize: "0.78rem", color: "var(--muted)" }}>
            {refreshedAt ? (
              <>Last refreshed {new Date(refreshedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</>
            ) : (
              loading ? "Loading…" : ""
            )}
            {totalCount > 0 && <span style={{ marginLeft: 8 }}>· {totalCount} item{totalCount === 1 ? "" : "s"} in feed</span>}
          </div>
        </div>
        <button
          onClick={() => { trackEvent("updates_refreshed", {}); load(); }}
          disabled={loading}
          style={{
            background: "rgba(26,143,212,0.10)",
            border: "1px solid rgba(26,143,212,0.30)",
            borderRadius: 6,
            color: "var(--accent, #1A8FD4)",
            padding: "5px 12px",
            fontSize: "0.78rem",
            fontWeight: 600,
            cursor: loading ? "default" : "pointer",
            opacity: loading ? 0.5 : 1,
          }}
        >
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </header>

      {/* The daily morning brief leads the surface — thesis health,
          calendar, and the one suggested action. De-gamified (no streak,
          no price-first chrome). The insights feed below is "what changed". */}
      <MorningBriefCard
        onOpenSymbol={onOpenResearch}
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
            padding: "32px 16px",
            textAlign: "center",
            color: "var(--muted)",
            background: "var(--bg-inset)",
            border: "1px dashed var(--border, rgba(255,255,255,0.08))",
            borderRadius: 12,
          }}
        >
          <div style={{ fontSize: "0.95rem", marginBottom: 6, color: "var(--text)" }}>
            Nothing new on your portfolio this morning
          </div>
          <div style={{ fontSize: "0.82rem", lineHeight: 1.5 }}>
            We&apos;ll keep watching earnings, ratings, news, and price moves on your
            holdings. Updates surface here when they happen.
            <br />
            <a
              href="#analysis"
              style={{ color: "var(--accent, #1A8FD4)", textDecoration: "none", fontWeight: 600, marginTop: 8, display: "inline-block" }}
            >
              See portfolio diagnostics →
            </a>
          </div>
        </div>
      )}

      {(["today", "yesterday", "earlier"] as GroupKey[]).map((key) => {
        const group = grouped[key];
        if (group.length === 0) return null;
        return (
          <section key={key} style={{ marginBottom: 18 }}>
            <h2
              style={{
                fontSize: "0.66rem",
                fontWeight: 700,
                textTransform: "uppercase",
                letterSpacing: "0.12em",
                color: "var(--muted)",
                opacity: 0.7,
                margin: "0 0 4px",
                paddingLeft: 4,
              }}
            >
              {GROUP_LABELS[key]}
              <span style={{ marginLeft: 8, fontWeight: 500, opacity: 0.6 }}>· {group.length}</span>
            </h2>
            {/* Feed-style stack: rows share a top divider, no inter-card gap */}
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
          </section>
        );
      })}
    </div>
  );
}
