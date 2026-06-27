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
import { useRedesign } from "@/lib/useRedesign";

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

// Held-name finding types — these carry a single resolvable symbol the user
// owns, so the decision they raise can route into authoring a view (capture)
// rather than only a chat investigation. Screener "top rated" chips
// (sector_gap) are NOT held names — they stay chat/research-only.
const HELD_NAME_TYPES = new Set<FindingType>([
  "concentration",
  "forensic",
  "etf_strategy",
  "factor_tilt",
  "earnings",
]);

// Resolve the single held symbol a finding is about (if any). Direct-symbol
// findings (concentration/forensic/etf_strategy) carry `finding.symbol`;
// a single-name earnings finding falls back to its lone earningTag. Multi-name
// findings (HHI/correlation/sector_gap, or earnings with several names)
// resolve to null → the capture CTA is omitted gracefully.
function resolveHeldSymbol(finding: Finding): string | null {
  if (!HELD_NAME_TYPES.has(finding.type)) return null;
  if (finding.symbol) return finding.symbol;
  if (finding.type === "earnings" && finding.earningTags?.length === 1) {
    return finding.earningTags[0].symbol;
  }
  return null;
}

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
  const rd = useRedesign();

  // CTA plan 2a — for findings about a held name, route the decision into
  // authoring a view (capture), not only chat. Opens the symbol's Brief via
  // the existing symbol-nav path, then fires `dawo-conviction-focus` so the
  // Brief's YourConvictions capture scrolls into focus + opens its form. The
  // user authors the call; Dawo keeps the record (research, not advice).
  // rd-gated; omitted when no single held symbol resolves.
  const heldSymbol = resolveHeldSymbol(finding);
  const showCapture = rd && !!heldSymbol && !!onOpenResearch;
  const makeYourCall = () => {
    if (!heldSymbol) return;
    onOpenResearch?.(heldSymbol);
    if (typeof window !== "undefined") {
      // Defer so the freshly-mounted Brief registers its focus listener before
      // the event fires (the listener re-binds per symbol on mount).
      window.setTimeout(() => {
        window.dispatchEvent(
          new CustomEvent("dawo-conviction-focus", { detail: { symbol: heldSymbol } }),
        );
      }, 350);
    }
  };
  const captureCta = showCapture ? (
    <button
      className={severity === "high" ? "anInvestigateCardCta" : "rptExploreBtn"}
      onClick={makeYourCall}
      disabled={disabled}
    >
      Make your call on {heldSymbol} →
    </button>
  ) : null;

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
        <div className="anInvestigateCardCtas">
          <button
            className="anInvestigateCardCta"
            onClick={() => onInvestigate(cta.prompt)}
            disabled={disabled}
          >
            {cta.label}
          </button>
          {captureCta}
        </div>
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
      <div className="rptExploreBtnRow">
        <button
          className="rptExploreBtn"
          onClick={() => onInvestigate(cta.prompt)}
          disabled={disabled}
        >
          {cta.label}
        </button>
        {captureCta}
      </div>
    </div>
  );
}
