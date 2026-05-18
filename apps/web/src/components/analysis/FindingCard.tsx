"use client";

/**
 * FindingCard — hybrid card for the unified Findings section.
 *
 * High-severity findings use the rich icon+title+paragraph+CTA layout
 * (anInvestigateCard--*). Medium/info findings use the compact title +
 * 1-line explanation + small CTA layout (rptAttentionCard--*). Sits in
 * one CSS grid so the two layouts mix naturally.
 */

import React from "react";

export type FindingSeverity = "high" | "medium" | "info";

export type FindingType =
  | "concentration"
  | "hhi"
  | "forensic"
  | "etf_strategy"
  | "rebalancing"
  | "correlation"
  | "earnings"
  | "factor_tilt"
  | "sector_gap";

export type FindingChip = { symbol: string; score?: number | null };

export type Finding = {
  severity: FindingSeverity;
  type: FindingType;
  title: string;
  description: string;
  symbol?: string | null;
  sectorChips?: FindingChip[];
  earningTags?: { symbol: string; date?: string | null }[];
  cta: { label: string; prompt: string };
};

type Props = {
  finding: Finding;
  onInvestigate: (prompt: string) => void;
  onOpenResearch?: (symbol: string) => void;
  disabled?: boolean;
};

const SEVERITY_TO_RICH_VARIANT: Record<FindingType, string> = {
  concentration: "warning",
  hhi: "warning",
  forensic: "warning",
  correlation: "warning",
  etf_strategy: "info",
  rebalancing: "info",
  earnings: "info",
  factor_tilt: "info",
  sector_gap: "opportunity",
};

function Icon({ type }: { type: FindingType }) {
  switch (type) {
    case "concentration":
    case "hhi":
    case "forensic":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
          <line x1="12" y1="9" x2="12" y2="13" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      );
    case "correlation":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M22 12h-4l-3 9L9 3l-3 9H2" />
        </svg>
      );
    case "earnings":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
          <line x1="16" y1="2" x2="16" y2="6" />
          <line x1="8" y1="2" x2="8" y2="6" />
          <line x1="3" y1="10" x2="21" y2="10" />
        </svg>
      );
    case "factor_tilt":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 20V10" />
          <path d="M18 20V4" />
          <path d="M6 20v-4" />
        </svg>
      );
    case "sector_gap":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="11" cy="11" r="8" />
          <path d="m21 21-4.3-4.3" />
        </svg>
      );
    default:
      return null;
  }
}

export function FindingCard({ finding, onInvestigate, onOpenResearch, disabled }: Props) {
  const { severity, type, title, description, sectorChips, earningTags, cta } = finding;

  if (severity === "high") {
    const variant = SEVERITY_TO_RICH_VARIANT[type] || "warning";
    return (
      <div className={`anInvestigateCard anInvestigateCard--${variant}`}>
        <div className="anInvestigateCardIcon">
          <Icon type={type} />
        </div>
        <div className="anInvestigateCardTitle">{title}</div>
        <div className="anInvestigateCardDesc">
          {description}
          {sectorChips && sectorChips.length > 0 && (
            <span className="anInvestigateCardStocks">
              {" "}Top rated:{" "}
              {sectorChips.map((s) => (
                <button
                  key={s.symbol}
                  className="anInvestigateStockChip"
                  onClick={() => onOpenResearch?.(s.symbol)}
                >
                  {s.symbol}
                  {s.score != null ? ` (${s.score.toFixed(0)})` : ""}
                </button>
              ))}
            </span>
          )}
          {earningTags && earningTags.length > 0 && (
            <>
              {" "}
              {earningTags.slice(0, 5).map((e) => (
                <span key={e.symbol} className="anInvestigateEarningTag">
                  {e.symbol}
                  {e.date ? ` ${e.date}` : ""}
                </span>
              ))}
            </>
          )}
        </div>
        <button
          className="anInvestigateCardCta"
          onClick={() => onInvestigate(cta.prompt)}
          disabled={disabled}
        >
          {cta.label}
        </button>
      </div>
    );
  }

  // Compact row for medium / info severity.
  const compactClass = `rptAttentionCard rptAttentionCard--${severity}`;
  return (
    <div className={compactClass}>
      <div className="rptAttentionTitle">{title}</div>
      <div className="rptAttentionDetail">
        {description}
        {sectorChips && sectorChips.length > 0 && (
          <span className="anInvestigateCardStocks">
            {" "}Top rated:{" "}
            {sectorChips.map((s) => (
              <button
                key={s.symbol}
                className="anInvestigateStockChip"
                onClick={() => onOpenResearch?.(s.symbol)}
              >
                {s.symbol}
                {s.score != null ? ` (${s.score.toFixed(0)})` : ""}
              </button>
            ))}
          </span>
        )}
        {earningTags && earningTags.length > 0 && (
          <>
            {" "}
            {earningTags.slice(0, 5).map((e) => (
              <span key={e.symbol} className="anInvestigateEarningTag">
                {e.symbol}
                {e.date ? ` ${e.date}` : ""}
              </span>
            ))}
          </>
        )}
      </div>
      <button
        className="rptExploreBtn"
        onClick={() => onInvestigate(cta.prompt)}
        disabled={disabled}
      >
        {cta.label}
      </button>
    </div>
  );
}
