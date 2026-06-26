"use client";

/**
 * InsightCard — feed-style row for the Updates surface.
 *
 * 2026-05-18 (iteration 2) — redesigned from the previous rich/compact
 * dual layout to a single feed-row treatment that matches the rest of
 * the product's visual language (muted background, thin accent border
 * for urgency, hover-reveal secondary controls).
 *
 * Anatomy:
 *  - 3px left accent bar (color keyed to urgency)
 *  - Tight padding, single line spacing
 *  - Type icon (16px, muted) + symbol pill (small, accent-coloured)
 *  - Headline in normal weight
 *  - Detail in muted text on the next line (single-line clamp by
 *    default; click to expand)
 *  - CTA + 👍/👎 + dismiss controls revealed on hover OR after a
 *    short dwell, so the resting state stays minimal
 *
 * Lifecycle (unchanged from iteration 1): PostHog events on shown /
 * clicked / dismissed / reacted / acted_on. Parent (UpdatesScreen)
 * fires viewInsight(id) via IntersectionObserver.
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
  /** First row in a section hides its top divider so the feed groups
   *  read cleanly. */
  isFirstInGroup?: boolean;
};

function typeIcon(type: string) {
  const stroke = "currentColor";
  switch (type) {
    case "forensic_flag":
    case "big_price_move":
    case "earnings_beat_miss":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
          <line x1="12" y1="9" x2="12" y2="13" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      );
    case "earnings_upcoming":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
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
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
          <polyline points="16 7 22 7 22 13" />
        </svg>
      );
    case "material_event":
    case "news_sentiment":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        </svg>
      );
    case "market_context":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <line x1="12" y1="20" x2="12" y2="10" />
          <line x1="18" y1="20" x2="18" y2="4" />
          <line x1="6" y1="20" x2="6" y2="16" />
        </svg>
      );
    default:
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="16" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12.01" y2="8" />
        </svg>
      );
  }
}

function accentColor(urgency: string): string {
  if (urgency === "high") return "var(--tone-bad, #ef4444)";
  if (urgency === "low") return "var(--bg-inset)";
  return "var(--tone-warn, #eab308)";
}

// Compact relative time ("3m"/"5h"/"2d") — the feed now groups by category,
// so each row carries its own recency.
function relTime(iso?: string | null): string {
  if (!iso) return "";
  const t = new Date(iso.includes("Z") || iso.includes("+") ? iso : iso + "Z").getTime();
  if (!Number.isFinite(t)) return "";
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (s < 3600) return `${Math.max(1, Math.floor(s / 60))}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export function InsightCard({ insight, positionInFeed, onOpenResearch, onDismissed, isFirstInGroup }: Props) {
  const [hidden, setHidden] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [reactionTaken, setReactionTaken] = useState<string | null>(insight.reaction);
  const { sendMessage } = useChat();
  const mountedAt = (insight as any).__mountedAt ?? Date.now();
  const symbol = insight.symbol || null;
  const accent = accentColor(insight.urgency);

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

  const onDismiss = async (e?: React.MouseEvent) => {
    e?.stopPropagation();
    setHidden(true);
    trackEvent("insight_dismissed", {
      insight_id: insight.id,
      type: insight.type,
      time_since_shown_ms: Date.now() - mountedAt,
    });
    try { await dismissAdvisorInsight(insight.id); } catch { /* best-effort */ }
    onDismissed?.(insight.id);
  };

  // Whether this insight has a concrete next step (a symbol to research or a
  // canned chat action). When neither exists, the card used to be a dead-end —
  // a headline with no CTA. We fall back to "Ask Dawo about this →" (below).
  const hasConcreteCta =
    !!symbol || (insight.action_type === "navigate_chat" && !!insight.action);

  const onCta = async (e?: React.MouseEvent) => {
    e?.stopPropagation();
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
    } else {
      // Fallback for symbol-less, action-less insights — take the headline (+
      // detail for context) into the chat so the user can follow up instead of
      // hitting a dead-end. Research-not-advice: it's a question, not an action.
      const ctx = insight.detail
        ? `${insight.headline} — ${insight.detail}`
        : insight.headline;
      try { sendMessage(`Tell me more about this: ${ctx}`); } catch { /* no-op */ }
    }
  };

  const onReact = async (reaction: "useful" | "not_useful", e?: React.MouseEvent) => {
    e?.stopPropagation();
    setReactionTaken(reaction);
    trackEvent("insight_reacted", {
      insight_id: insight.id,
      type: insight.type,
      reaction,
    });
    try { await reactToInsight(insight.id, reaction); } catch { /* best-effort */ }
  };

  const ctaLabel = (() => {
    if (insight.action_type === "navigate_chat" && insight.action) return insight.action;
    if (symbol) return `Research ${symbol}`;
    // No symbol + no canned action — offer to continue the thread in chat
    // rather than leaving the row a dead-end.
    if (!hasConcreteCta) return "Ask Dawo about this";
    return null;
  })();

  const showControls = hovered || expanded;

  return (
    <article
      data-insight-id={insight.id}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onClick={() => setExpanded((v) => !v)}
      style={{
        position: "relative",
        padding: "10px 12px 10px 16px",
        borderRadius: 6,
        background: hovered ? "var(--bg-inset)" : "transparent",
        borderTop: isFirstInGroup ? "none" : "1px solid var(--border)",
        cursor: "pointer",
        transition: "background 0.12s ease",
      }}
    >
      {/* Left accent bar */}
      <span
        aria-hidden
        style={{
          position: "absolute",
          left: 0,
          top: 12,
          bottom: 12,
          width: 3,
          borderRadius: 2,
          background: accent,
        }}
      />

      <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
        {/* Type icon — muted, small */}
        <span
          aria-hidden
          style={{ flexShrink: 0, marginTop: 3, color: "var(--muted)", opacity: 0.7 }}
        >
          {typeIcon(insight.type)}
        </span>

        {/* Headline + detail block */}
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {symbol && (
              <span
                style={{
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  padding: "1px 6px",
                  background: "rgba(26,143,212,0.10)",
                  color: "var(--accent, #1A8FD4)",
                  borderRadius: 3,
                  letterSpacing: "0.04em",
                }}
              >
                {symbol}
              </span>
            )}
            <span style={{ fontSize: "0.86rem", fontWeight: 500, color: "var(--text)", lineHeight: 1.35 }}>
              {insight.headline}
            </span>
            {relTime(insight.created_at || insight.insight_date) && (
              <span style={{ marginLeft: "auto", fontSize: "0.66rem", color: "var(--muted)", whiteSpace: "nowrap", flexShrink: 0, alignSelf: "flex-start", marginTop: 2 }}>
                {relTime(insight.created_at || insight.insight_date)}
              </span>
            )}
          </div>
          {insight.detail && (
            <div
              style={{
                marginTop: 3,
                fontSize: "0.78rem",
                color: "var(--muted)",
                lineHeight: 1.5,
                overflow: "hidden",
                display: "-webkit-box",
                WebkitBoxOrient: "vertical" as const,
                WebkitLineClamp: expanded ? undefined : 1,
              }}
            >
              {insight.detail}
            </div>
          )}
          {/* Inline controls — revealed on hover OR when expanded */}
          {showControls && (
            <div
              style={{
                marginTop: 8,
                display: "flex",
                alignItems: "center",
                gap: 14,
                fontSize: "0.74rem",
              }}
            >
              {ctaLabel && (
                <button
                  onClick={onCta}
                  style={{
                    background: "transparent",
                    border: "none",
                    color: "var(--accent, #1A8FD4)",
                    padding: 0,
                    fontWeight: 600,
                    fontSize: "0.74rem",
                    cursor: "pointer",
                  }}
                >
                  {ctaLabel} →
                </button>
              )}
              <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 4 }}>
                <button
                  onClick={(e) => onReact("useful", e)}
                  disabled={reactionTaken === "useful"}
                  title="Useful"
                  aria-label="Mark useful"
                  style={{
                    background: reactionTaken === "useful" ? "rgba(34,197,94,0.10)" : "transparent",
                    border: "none",
                    borderRadius: 4,
                    padding: "2px 4px",
                    fontSize: "0.85rem",
                    cursor: reactionTaken ? "default" : "pointer",
                    opacity: reactionTaken && reactionTaken !== "useful" ? 0.3 : 0.7,
                    lineHeight: 1,
                  }}
                >
                  👍
                </button>
                <button
                  onClick={(e) => onReact("not_useful", e)}
                  disabled={reactionTaken === "not_useful"}
                  title="Not useful"
                  aria-label="Mark not useful"
                  style={{
                    background: reactionTaken === "not_useful" ? "rgba(239,68,68,0.10)" : "transparent",
                    border: "none",
                    borderRadius: 4,
                    padding: "2px 4px",
                    fontSize: "0.85rem",
                    cursor: reactionTaken ? "default" : "pointer",
                    opacity: reactionTaken && reactionTaken !== "not_useful" ? 0.3 : 0.7,
                    lineHeight: 1,
                  }}
                >
                  👎
                </button>
                <button
                  onClick={onDismiss}
                  title="Dismiss"
                  aria-label="Dismiss insight"
                  style={{
                    background: "transparent",
                    border: "none",
                    color: "var(--muted)",
                    fontSize: "1rem",
                    padding: "0 4px",
                    cursor: "pointer",
                    opacity: 0.6,
                    lineHeight: 1,
                  }}
                >
                  ×
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
