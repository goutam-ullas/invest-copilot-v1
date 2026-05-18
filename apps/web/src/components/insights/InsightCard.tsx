"use client";

/**
 * InsightCard — shared rich card for the Updates feed.
 *
 * 2026-05-18 (Updates rebuild C5). Replaces the inline insight card markup
 * that lived inside AnalysisTerminal's renderInsights() and the simpler
 * row layouts on TodayScreen / DailyBriefCard. Two layouts driven by
 * `urgency`:
 *
 *  - "high"  → rich card with icon + title + paragraph + prominent CTA
 *  - others  → compact row with title + 1-line detail + small CTA
 *
 * Lifecycle hooks (all PostHog-tracked):
 *  - view: fires once the card crosses into the viewport (≥50% visible
 *    for ≥800ms), via IntersectionObserver in the parent (UpdatesScreen).
 *    Parent calls `onView(insight.id)` once per card.
 *  - click CTA: opens research / chat per `action_type`; fires
 *    insight_clicked + insight_acted_on.
 *  - dismiss: hides the card + fires insight_dismissed.
 *  - reaction: 👍 / 👎 buttons reveal after the card has been mounted
 *    for ≥3s (avoids capturing accidental burst-reactions during scroll).
 */

import { useEffect, useState } from "react";
import type { InsightFeedItem } from "@/lib/client";
import {
  dismissAdvisorInsight,
  reactToInsight,
  actOnInsight,
} from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import { trackEvent } from "@/providers/PostHogProvider";

type Props = {
  insight: InsightFeedItem;
  positionInFeed?: number;
  onOpenResearch: (symbol: string) => void;
  onDismissed?: (id: number) => void;
};

function typeIcon(type: string) {
  // Small, consistent visual treatment per type bucket.
  const stroke = "currentColor";
  switch (type) {
    case "forensic_flag":
    case "big_price_move":
    case "earnings_beat_miss":
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
          <line x1="12" y1="9" x2="12" y2="13" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      );
    case "earnings_upcoming":
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
          <line x1="16" y1="2" x2="16" y2="6" />
          <line x1="8" y1="2" x2="8" y2="6" />
          <line x1="3" y1="10" x2="21" y2="10" />
        </svg>
      );
    case "rating_change":
    case "estimate_revision":
    case "conviction_change":
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
          <polyline points="16 7 22 7 22 13" />
        </svg>
      );
    case "material_event":
    case "news_sentiment":
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        </svg>
      );
    case "market_context":
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <line x1="12" y1="20" x2="12" y2="10" />
          <line x1="18" y1="20" x2="18" y2="4" />
          <line x1="6" y1="20" x2="6" y2="16" />
        </svg>
      );
    case "portfolio_pulse":
    case "portfolio_all_clear":
    case "action_reminder":
    default:
      return (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="16" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12.01" y2="8" />
        </svg>
      );
  }
}

function urgencyAccent(urgency: string): { color: string; bg: string; border: string } {
  if (urgency === "high") {
    return { color: "rgba(239,68,68,0.95)", bg: "rgba(239,68,68,0.06)", border: "rgba(239,68,68,0.25)" };
  }
  if (urgency === "low") {
    return { color: "var(--muted)", bg: "transparent", border: "rgba(255,255,255,0.05)" };
  }
  return { color: "rgba(234,179,8,0.95)", bg: "rgba(234,179,8,0.04)", border: "rgba(234,179,8,0.18)" };
}

export function InsightCard({ insight, positionInFeed, onOpenResearch, onDismissed }: Props) {
  const [hidden, setHidden] = useState(false);
  const [reactionTaken, setReactionTaken] = useState<string | null>(insight.reaction);
  const [reactionVisible, setReactionVisible] = useState(false);
  const { sendMessage } = useChat();
  const accent = urgencyAccent(insight.urgency);
  const isRich = insight.urgency === "high";
  const mountedAt = (insight as any).__mountedAt ?? Date.now();
  const symbol = insight.symbol || null;

  // Reveal reaction row after a short delay so we don't capture accidental
  // taps during fast scrolling.
  useEffect(() => {
    const t = setTimeout(() => setReactionVisible(true), 3000);
    return () => clearTimeout(t);
  }, []);

  // Fire insight_shown once on mount.
  useEffect(() => {
    trackEvent("insight_shown", {
      insight_id: insight.id,
      type: insight.type,
      urgency: insight.urgency,
      symbol,
      position_in_feed: positionInFeed,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (hidden) return null;

  const onDismiss = async () => {
    setHidden(true);
    trackEvent("insight_dismissed", {
      insight_id: insight.id,
      type: insight.type,
      time_since_shown_ms: Date.now() - mountedAt,
    });
    try { await dismissAdvisorInsight(insight.id); } catch { /* best-effort */ }
    onDismissed?.(insight.id);
  };

  const onCta = async () => {
    trackEvent("insight_clicked", {
      insight_id: insight.id,
      type: insight.type,
      action_type: insight.action_type ?? null,
      symbol,
    });
    try { await actOnInsight(insight.id); } catch { /* best-effort */ }
    trackEvent("insight_acted_on", { insight_id: insight.id, type: insight.type });
    if (insight.action_type === "open_research" && symbol) {
      onOpenResearch(symbol);
    } else if (insight.action_type === "navigate_chat" && insight.action) {
      try { sendMessage(insight.action); } catch { /* no-op */ }
    } else if (symbol) {
      onOpenResearch(symbol);
    }
  };

  const onReact = async (reaction: "useful" | "not_useful") => {
    setReactionTaken(reaction);
    trackEvent("insight_reacted", {
      insight_id: insight.id,
      type: insight.type,
      reaction,
    });
    try { await reactToInsight(insight.id, reaction); } catch { /* best-effort */ }
  };

  const ctaLabel = (() => {
    if (insight.action_type === "navigate_chat" && insight.action) return insight.action + " →";
    if (symbol) return `Open ${symbol} research →`;
    return null;
  })();

  return (
    <article
      data-insight-id={insight.id}
      style={{
        padding: isRich ? "14px 16px" : "10px 14px",
        background: accent.bg,
        border: `1px solid ${accent.border}`,
        borderRadius: 10,
        display: "flex",
        alignItems: "flex-start",
        gap: 12,
      }}
    >
      <span
        style={{
          flexShrink: 0,
          marginTop: 2,
          color: accent.color,
        }}
        aria-hidden
      >
        {typeIcon(insight.type)}
      </span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {symbol && (
            <span
              style={{
                fontSize: "0.66rem",
                fontWeight: 700,
                padding: "1px 8px",
                background: "rgba(26,143,212,0.12)",
                border: "1px solid rgba(26,143,212,0.3)",
                color: "var(--accent, #1A8FD4)",
                borderRadius: 4,
                letterSpacing: "0.04em",
              }}
            >
              {symbol}
            </span>
          )}
          <span style={{ fontSize: isRich ? "0.92rem" : "0.84rem", fontWeight: 600, color: "var(--text)" }}>
            {insight.headline}
          </span>
        </div>
        {insight.detail && (
          <div
            style={{
              marginTop: 6,
              fontSize: isRich ? "0.84rem" : "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            {insight.detail}
          </div>
        )}
        <div style={{ marginTop: 10, display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          {ctaLabel && (
            <button
              onClick={onCta}
              style={{
                background: "rgba(26,143,212,0.16)",
                border: "1px solid rgba(26,143,212,0.4)",
                borderRadius: 6,
                color: "var(--accent, #1A8FD4)",
                padding: "4px 10px",
                fontSize: "0.74rem",
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              {ctaLabel}
            </button>
          )}
          {reactionVisible && (
            <div style={{ display: "flex", gap: 4, marginLeft: "auto" }}>
              <button
                onClick={() => onReact("useful")}
                disabled={reactionTaken === "useful"}
                title="Useful"
                style={{
                  background: reactionTaken === "useful" ? "rgba(34,197,94,0.12)" : "transparent",
                  border: "1px solid rgba(255,255,255,0.08)",
                  borderRadius: 6,
                  padding: "2px 8px",
                  fontSize: "0.8rem",
                  cursor: reactionTaken ? "default" : "pointer",
                  opacity: reactionTaken && reactionTaken !== "useful" ? 0.4 : 1,
                }}
              >
                👍
              </button>
              <button
                onClick={() => onReact("not_useful")}
                disabled={reactionTaken === "not_useful"}
                title="Not useful"
                style={{
                  background: reactionTaken === "not_useful" ? "rgba(239,68,68,0.12)" : "transparent",
                  border: "1px solid rgba(255,255,255,0.08)",
                  borderRadius: 6,
                  padding: "2px 8px",
                  fontSize: "0.8rem",
                  cursor: reactionTaken ? "default" : "pointer",
                  opacity: reactionTaken && reactionTaken !== "not_useful" ? 0.4 : 1,
                }}
              >
                👎
              </button>
            </div>
          )}
        </div>
      </div>
      <button
        onClick={onDismiss}
        title="Dismiss"
        aria-label="Dismiss insight"
        style={{
          flexShrink: 0,
          background: "transparent",
          border: "none",
          color: "var(--muted)",
          fontSize: "1.1rem",
          padding: 0,
          cursor: "pointer",
          opacity: 0.5,
          lineHeight: 1,
        }}
      >
        ×
      </button>
    </article>
  );
}
