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

const CHANNEL_CONFIG: Record<string, { label: string; color: string; bg: string; explanation: string }> = {
  highest_upside: {
    label: "Highest Upside",
    color: "#22c55e",
    bg: "rgba(34,197,94,0.12)",
    explanation: "Largest probability-weighted scenario-base upside in the universe \u2014 research output, not a buy call",
  },
  // Path C (2026-05-18) \u2014 reframed from "Goal Aligned" to a
  // methodology-anchored label. The data flag is unchanged
  // (style/horizon/risk overlap with the user's selected strategy
  // archetype); only the label + tooltip change so the surface reads
  // as a research methodology, not a personalized investment-advice
  // recommendation.
  goal_alignment: {
    label: "Style Match",
    color: "#9333ea",
    bg: "rgba(147,51,234,0.12)",
    explanation: "Names whose risk / horizon profile overlaps with the strategy archetype you selected \u2014 a research-methodology filter, not a recommendation that they fit your individual circumstances",
  },
  // Path C (2026-05-18) \u2014 tooltip rephrased from "fills a gap in
  // your allocation" (action-prescriptive) to "in a sector you don't
  // currently hold" (diagnostic observation of portfolio state).
  portfolio_fit: {
    label: "Sector Gap",
    color: "#1A8FD4",
    bg: "rgba(26,143,212,0.12)",
    explanation: "Companies in sectors you don't currently hold \u2014 surfaced for coverage diversification, not as a recommendation to add a position",
  },
  contrarian: {
    label: "Contrarian",
    color: "#eab308",
    bg: "rgba(234,179,8,0.12)",
    explanation: "POSITIVE verdict despite bearish market signals \u2014 potential mispricing, research output only",
  },
  // Legacy aliases \u2014 shown identically to their Phase 7.23g successors
  // so any in-flight responses using old channel names still render.
  high_conviction: {
    label: "Highest Upside",
    color: "#22c55e",
    bg: "rgba(34,197,94,0.12)",
    explanation: "Biggest probability-weighted return \u2014 our Lead Analyst sees the most room to run here",
  },
  momentum: {
    label: "Highest Upside",
    color: "#22c55e",
    bg: "rgba(34,197,94,0.12)",
    explanation: "Biggest probability-weighted return \u2014 our Lead Analyst sees the most room to run here",
  },
};

const DEFAULT_CHANNEL = {
  label: "Opportunity",
  color: "var(--muted)",
  bg: "rgba(255,255,255,0.06)",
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
          gap: 4,
          padding: compact ? "2px 6px" : "3px 10px",
          borderRadius: 10,
          background: config.bg,
          border: `1px solid ${config.color}30`,
          color: config.color,
          fontSize: compact ? "0.6rem" : "0.66rem",
          fontWeight: 700,
          letterSpacing: "0.03em",
          whiteSpace: "nowrap",
        }}
      >
        {config.label}
        {showTooltip && !compact && (
          <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ opacity: 0.5 }}>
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
