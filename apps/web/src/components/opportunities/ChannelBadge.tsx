"use client";

import { useState } from "react";

type Channel = "high_conviction" | "contrarian" | "portfolio_fit" | "momentum" | string;

const CHANNEL_CONFIG: Record<string, { label: string; color: string; bg: string; explanation: string }> = {
  high_conviction: {
    label: "High Conviction",
    color: "#22c55e",
    bg: "rgba(34,197,94,0.12)",
    explanation: "Deep-analyzed with strong evidence across quality, valuation, and momentum signals",
  },
  portfolio_fit: {
    label: "Portfolio Fit",
    color: "#1A8FD4",
    bg: "rgba(26,143,212,0.12)",
    explanation: "Addresses a gap in your portfolio allocation and matches your investment style",
  },
  contrarian: {
    label: "Contrarian",
    color: "#eab308",
    bg: "rgba(234,179,8,0.12)",
    explanation: "Our analysis disagrees with negative market consensus \u2014 potential mispricing",
  },
  momentum: {
    label: "Momentum",
    color: "#a78bfa",
    bg: "rgba(167,139,250,0.12)",
    explanation: "Strong technical and fundamental momentum with quant-scored validation",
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
