"use client";

/**
 * OpportunitiesGrid — shared shell for the Opportunities surface.
 *
 * Layout:
 *
 *   1. Channel chip row (filter)  — All · Goal aligned · Portfolio fit · …
 *   2. Sort dropdown               — Score · Conviction · Upside · Symbol
 *   3. Unified card grid           — all (or filtered) cards, one variant
 *
 * Mounted by both `PortfolioScreen` (variant="compact") and
 * `AnalysisTerminal` (variant="standard"). All cards get the same
 * treatment — the previous "Spotlight · top idea" lift has been removed.
 *
 * Backend data unchanged — we just stop grouping by `channel` for layout
 * and let the user filter via chips. The channel badge still renders
 * inside every card so the taxonomy is visible without a group header.
 */

import { useMemo, useState } from "react";
import type { UnifiedOpportunity } from "@/lib/types";
import {
  OpportunityCard,
  type ResearchContext,
} from "./OpportunityCard";
import { getChannelConfig } from "./ChannelBadge";

const CHANNEL_ORDER = [
  "goal_alignment",
  "portfolio_fit",
  "contrarian",
  "highest_upside",
] as const;

type SortKey = "score" | "conviction" | "upside" | "symbol";

const SORT_LABELS: Record<SortKey, string> = {
  score: "Score",
  conviction: "Conviction",
  upside: "Upside",
  symbol: "Symbol A-Z",
};

function sortOpps(opps: UnifiedOpportunity[], key: SortKey): UnifiedOpportunity[] {
  const copy = opps.slice();
  switch (key) {
    case "score":
      copy.sort((a, b) => (b.opportunity_score ?? 0) - (a.opportunity_score ?? 0));
      break;
    case "conviction":
      copy.sort((a, b) => (b.conviction ?? 0) - (a.conviction ?? 0));
      break;
    case "upside":
      copy.sort((a, b) => (b.upside_pct ?? 0) - (a.upside_pct ?? 0));
      break;
    case "symbol":
      copy.sort((a, b) => a.symbol.localeCompare(b.symbol));
      break;
  }
  return copy;
}

type Props = {
  opportunities: UnifiedOpportunity[];
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  /** "compact" for Portfolio (scan), "standard" for Analysis (deeper). */
  variant: "compact" | "standard";
  /** Cap visible cards. */
  limit?: number;
  /** Empty-state copy variants. */
  emptyState: {
    deepAnalyzedCount?: number;
    droppedBelowFloor?: number;
    isWarming?: boolean;
    isLoaded?: boolean;
  };
  /** Pro-gating CTA appended below the grid (Analysis page only). */
  upgradeCTA?: React.ReactNode;
};

export function OpportunitiesGrid({
  opportunities,
  onOpenResearch,
  variant,
  limit,
  emptyState,
  upgradeCTA,
}: Props) {
  const [activeChannel, setActiveChannel] = useState<string>("all");
  const [sortKey, setSortKey] = useState<SortKey>("score");

  // Channel counts — full taxonomy even when 0 so disabled chips render.
  const channelCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const ch of CHANNEL_ORDER) counts[ch] = 0;
    for (const o of opportunities) {
      const ch = (o.channel as string) || "highest_upside";
      counts[ch] = (counts[ch] ?? 0) + 1;
    }
    return counts;
  }, [opportunities]);

  const deck = useMemo(() => {
    const filtered =
      activeChannel === "all"
        ? opportunities
        : opportunities.filter((o) => o.channel === activeChannel);
    const sorted = sortOpps(filtered, sortKey);
    return limit ? sorted.slice(0, limit) : sorted;
  }, [opportunities, activeChannel, sortKey, limit]);

  // ── Empty states ────────────────────────────────────────────────────────
  if (opportunities.length === 0) {
    const { deepAnalyzedCount, droppedBelowFloor, isWarming, isLoaded } = emptyState;
    let copy: string;
    if (isLoaded === false) {
      copy = "Scanning for opportunities...";
    } else if (isWarming) {
      copy = `Deep analysis in progress${
        deepAnalyzedCount ? ` — ${deepAnalyzedCount} stocks analyzed so far` : ""
      }...`;
    } else if (droppedBelowFloor && droppedBelowFloor > 0) {
      copy = `${
        deepAnalyzedCount ?? droppedBelowFloor
      } scanned · all below confidence threshold today. Check back as new analyses land.`;
    } else if (deepAnalyzedCount) {
      copy = `Scanned ${deepAnalyzedCount} deeply-analyzed stocks — no strong opportunities surface right now. Check back as new analyses land.`;
    } else {
      copy = "Scanning the market for opportunities...";
    }
    return (
      <div
        style={{
          textAlign: "center",
          padding: "24px 0",
          opacity: 0.6,
          fontSize: "0.85rem",
        }}
      >
        {copy}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Path C (2026-05-18) — research-publication chip. Cards on this
          grid are research output, not personalized recommendations. */}
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          padding: "4px 10px",
          borderRadius: 6,
          background: "rgba(26,143,212,0.08)",
          border: "1px solid rgba(26,143,212,0.18)",
          alignSelf: "flex-start",
          fontSize: "0.7rem",
          color: "var(--muted)",
          letterSpacing: "0.02em",
        }}
        title="Opportunities are universal research output derived from the same Lead Analyst pipeline served to every user. They are not personalized investment advice."
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="16" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12.01" y2="8" />
        </svg>
        <span>Research output · not personalized investment advice</span>
      </div>
      {/* Chip row + sort */}
      <div
        style={{
          display: "flex",
          gap: 12,
          alignItems: "center",
          flexWrap: "wrap",
          rowGap: 8,
        }}
      >
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", flex: 1 }}>
          <ChannelChip
            label="All"
            count={opportunities.length}
            active={activeChannel === "all"}
            onClick={() => setActiveChannel("all")}
            color="var(--accent, #1A8FD4)"
          />
          {CHANNEL_ORDER.map((ch) => {
            const count = channelCounts[ch] ?? 0;
            const cfg = getChannelConfig(ch);
            return (
              <ChannelChip
                key={ch}
                label={cfg.label}
                count={count}
                active={activeChannel === ch}
                disabled={count === 0}
                onClick={() => setActiveChannel(ch)}
                color={cfg.color}
              />
            );
          })}
        </div>
        <label
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: "0.7rem",
            color: "var(--muted)",
            letterSpacing: "0.03em",
          }}
        >
          <span style={{ textTransform: "uppercase", fontWeight: 700 }}>Sort</span>
          <select
            value={sortKey}
            onChange={(e) => setSortKey(e.target.value as SortKey)}
            style={{
              fontSize: "0.75rem",
              padding: "4px 8px",
              borderRadius: 6,
              border: "1px solid var(--border)",
              background: "var(--card, #12121e)",
              color: "var(--text)",
              cursor: "pointer",
            }}
          >
            {(Object.keys(SORT_LABELS) as SortKey[]).map((k) => (
              <option key={k} value={k}>
                {SORT_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* Deck */}
      {deck.length > 0 ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns:
              variant === "compact"
                ? "repeat(auto-fill, minmax(180px, 1fr))"
                : "repeat(auto-fill, minmax(280px, 1fr))",
            gap: variant === "compact" ? 8 : 12,
          }}
        >
          {deck.map((idea) => (
            <OpportunityCard
              key={idea.symbol}
              opportunity={idea}
              variant={variant === "compact" ? "compact" : "standard"}
              onOpenResearch={onOpenResearch}
            />
          ))}
        </div>
      ) : (
        // Filtered to a channel that has 0 items (shouldn't happen since
        // disabled chips can't be clicked, but guard anyway).
        <div
          style={{
            textAlign: "center",
            padding: "16px 0",
            opacity: 0.5,
            fontSize: "0.8rem",
          }}
        >
          No opportunities in this channel right now.
        </div>
      )}

      {upgradeCTA}
    </div>
  );
}

// ── ChannelChip ─────────────────────────────────────────────────────────────

function ChannelChip({
  label,
  count,
  active,
  disabled,
  onClick,
  color,
}: {
  label: string;
  count: number;
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
  color: string;
}) {
  const tint = active && !disabled ? color : "var(--muted)";
  return (
    <button
      onClick={disabled ? undefined : onClick}
      disabled={disabled}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        padding: "5px 10px",
        borderRadius: 999,
        border: `1px solid ${
          active && !disabled ? `${color}66` : "var(--border)"
        }`,
        background:
          active && !disabled
            ? `${color}18`
            : disabled
            ? "rgba(255,255,255,0.02)"
            : "var(--card, #12121e)",
        color: tint,
        fontSize: "0.7rem",
        fontWeight: 600,
        letterSpacing: "0.02em",
        cursor: disabled ? "default" : "pointer",
        opacity: disabled ? 0.4 : 1,
        transition: "background 0.15s, border-color 0.15s",
        whiteSpace: "nowrap",
      }}
    >
      {label}
      <span
        style={{
          fontSize: "0.65rem",
          fontWeight: 700,
          opacity: 0.85,
          minWidth: 12,
          textAlign: "center",
        }}
      >
        {count}
      </span>
    </button>
  );
}
