"use client";

import { useState } from "react";

// Phase 7.23g taxonomy: highest_upside / portfolio_fit / goal_alignment / contrarian.
// high_conviction + momentum retired (see opportunities.py).
type Channel =
  | "highest_upside"
  | "portfolio_fit"
  | "goal_alignment"
  | "contrarian"
  // Legacy aliases kept so old response payloads don't crash the UI
  // during rollout. Mapped to the new visuals.
  | "high_conviction"
  | "momentum"
  | string;

// All channels share a neutral background + thin border; only the
// 6px leading dot is colored. Subtle palette so the four pills don't
// compete with the rest of the card. The Style Match channel no
// longer uses saturated purple \u2014 replaced with a calmer slate dot.
const CHANNEL_CONFIG: Record<string, { label: string; color: string; bg: string; explanation: string }> = {
  highest_upside: {
    label: "Highest Upside",
    color: "var(--tone-good, #4ade80)",
    bg: "var(--bg-inset)",
    explanation: "Largest probability-weighted scenario-base upside in the universe \u2014 research output, not a buy call",
  },
  goal_alignment: {
    label: "Style Match",
    color: "#7c8aa6",
    bg: "var(--bg-inset)",
    explanation: "Names whose risk / horizon profile overlaps with the strategy archetype you selected \u2014 a research-methodology filter, not a recommendation that they fit your individual circumstances",
  },
  portfolio_fit: {
    label: "Sector Gap",
    color: "var(--accent, #1A8FD4)",
    bg: "var(--bg-inset)",
    explanation: "Companies in sectors you don't currently hold \u2014 surfaced for coverage diversification, not as a recommendation to add a position",
  },
  contrarian: {
    label: "Contrarian",
    color: "var(--tone-warn, #fbbf24)",
    bg: "var(--bg-inset)",
    explanation: "POSITIVE verdict despite bearish market signals \u2014 potential mispricing, research output only",
  },
  // IPO channels
  ipo_upcoming: {
    label: "IPO Soon",
    color: "#a78bfa",
    bg: "var(--bg-inset)",
    explanation: "Upcoming IPO with research analysis \u2014 pricing assessment and first-trade outlook",
  },
  ipo_new: {
    label: "New IPO",
    color: "#a78bfa",
    bg: "var(--bg-inset)",
    explanation: "Recently priced IPO in its first week of trading \u2014 early assessment available",
  },
  ipo_tracking: {
    label: "IPO Watch",
    color: "#a78bfa",
    bg: "var(--bg-inset)",
    explanation: "Post-IPO tracking window \u2014 monitoring through lockup expiration",
  },
  // Legacy aliases \u2014 same visuals as their Phase 7.23g successors.
  high_conviction: {
    label: "Highest Upside",
    color: "var(--tone-good, #4ade80)",
    bg: "var(--bg-inset)",
    explanation: "Biggest probability-weighted return \u2014 our Lead Analyst sees the most room to run here",
  },
  momentum: {
    label: "Highest Upside",
    color: "var(--tone-good, #4ade80)",
    bg: "var(--bg-inset)",
    explanation: "Biggest probability-weighted return \u2014 our Lead Analyst sees the most room to run here",
  },
};

const DEFAULT_CHANNEL = {
  label: "Opportunity",
  color: "var(--muted)",
  bg: "var(--bg-inset)",
  explanation: "Investment opportunity identified by our analysis pipeline",
};

type Props = {
  channel: Channel;
  /** Show the explainer tooltip on hover */
  showTooltip?: boolean;
  /** Compact = smaller text, no tooltip */
  compact?: boolean;
};

export function ChannelBadge({ channel, showTooltip = true, compact = false }: Props) {
  const [tooltipVisible, setTooltipVisible] = useState(false);
  const config = CHANNEL_CONFIG[channel] || DEFAULT_CHANNEL;

  return (
    <span
      style={{ position: "relative", display: "inline-flex" }}
      onMouseEnter={() => showTooltip && setTooltipVisible(true)}
      onMouseLeave={() => setTooltipVisible(false)}
    >
      <span
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 5,
          padding: compact ? "2px 7px" : "3px 9px",
          borderRadius: 10,
          background: config.bg,
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          color: "var(--muted)",
          fontSize: compact ? "0.6rem" : "0.66rem",
          fontWeight: 600,
          letterSpacing: "0.03em",
          whiteSpace: "nowrap",
        }}
      >
        {/* Channel-keyed dot — the only colored element on the pill.
            The four pills now read as a calm family with their
            categorization carried by the dot rather than a saturated
            background. */}
        <span
          aria-hidden
          style={{
            width: 6,
            height: 6,
            borderRadius: "50%",
            background: config.color,
            flexShrink: 0,
          }}
        />
        {config.label}
        {showTooltip && !compact && (
          <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ opacity: 0.45 }}>
            <circle cx="12" cy="12" r="10" />
            <path d="M12 16v-4" />
            <path d="M12 8h.01" />
          </svg>
        )}
      </span>
      {tooltipVisible && (
        <div
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            left: 0,
            zIndex: 50,
            background: "var(--card, #12121e)",
            border: "1px solid var(--border)",
            borderRadius: 8,
            padding: "8px 12px",
            width: 240,
            fontSize: "0.75rem",
            color: "var(--text)",
            lineHeight: 1.5,
            boxShadow: "0 4px 16px rgba(0,0,0,0.4)",
          }}
        >
          <div style={{ fontWeight: 700, color: config.color, marginBottom: 4, fontSize: "0.7rem", letterSpacing: "0.04em", textTransform: "uppercase" as const }}>
            {config.label}
          </div>
          {config.explanation}
        </div>
      )}
    </span>
  );
}

/** Get channel configuration for use in other components. */
export function getChannelConfig(channel: string) {
  return CHANNEL_CONFIG[channel] || DEFAULT_CHANNEL;
}
