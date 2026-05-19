"use client";

/**
 * IdentityRow — top of the hero, two-line layout.
 *
 *   Row 1 (large): ← NVDA  $222.32  +63.99% 1Y  ·  52w rail  ·  MKT CAP
 *   Row 2 (small): Semiconductors · industry · [business-model pill]
 *
 * Replaces the prior IdentityRow + MarketStateRow stack. Price / day-
 * change / 52w rail / market cap fold into row 1 so the ticker sits
 * inline with the headline numbers. Sector + industry + business-model
 * classifier move below the symbol in a muted sub-line so the hero
 * doesn't waste a full row on enum chrome.
 *
 * The "Edit position / Delete" PositionActions cluster used to render
 * on the far right of this row; it has been removed in favour of the
 * PositionStrip below (which already surfaces shares / cost / P&L) and
 * the symbol-page's existing edit affordances. Removes ~80px of
 * horizontal chrome at the top of every page visit.
 */

import React from "react";
import { prettifyEnum, businessModelGloss } from "../shared/labelFormat";
import { useFormat } from "@/lib/useFormat";
import { useIsMobile } from "@/lib/useIsMobile";

export type IdentityRowProps = {
  symbol: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  isEtf?: boolean;
  /** modeling_frame.business_model classifier pill. */
  businessModel?: string | null;
  /** Back-arrow handler. When provided, renders an inline `←` button. */
  onClose?: () => void;

  // Market state (folded in from the retired MarketStateRow).
  price?: number | null;
  dayChangePct?: number | null;
  /** Window-based return (matches the chart's selected range). */
  windowChangePct?: number | null;
  windowLabel?: string | null;
  high52?: number | null;
  low52?: number | null;
  marketCap?: number | null;
  /** When the LA-time price drifted >5% from live, surface "Analyzed at $X · Nh ago". */
  analysisPrice?: number | null;
  analysisTs?: string | null;
};

function humanAgo(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    const secs = (Date.now() - d.getTime()) / 1000;
    if (secs < 60) return "just now";
    const mins = Math.round(secs / 60);
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.round(mins / 60);
    if (hrs < 48) return `${hrs}h ago`;
    const days = Math.round(hrs / 24);
    return `${days}d ago`;
  } catch {
    return null;
  }
}

export function IdentityRow({
  symbol,
  name,
  sector,
  industry,
  isEtf,
  businessModel,
  onClose,
  price,
  dayChangePct,
  windowChangePct,
  windowLabel,
  high52,
  low52,
  marketCap,
  analysisPrice,
  analysisTs,
}: IdentityRowProps) {
  const { fmtCC } = useFormat();
  const isMobile = useIsMobile();

  // Window-based return preferred; falls back to day change.
  const useWindowReturn =
    windowChangePct != null && Number.isFinite(windowChangePct);
  const changePct: number | null = useWindowReturn
    ? (windowChangePct as number)
    : dayChangePct ?? null;
  const changeLabel: string = useWindowReturn ? (windowLabel || "") : "TODAY";
  const changeColor =
    changePct == null
      ? "var(--muted)"
      : changePct >= 0
      ? "var(--tone-good, #4ade80)"
      : "var(--tone-bad, #f87171)";
  const changeTooltip = useWindowReturn
    ? `Total return over the last ${windowLabel}. Updates when you change the chart range below.`
    : `Change in stock price since yesterday's close.`;

  const showAnalysisDrift =
    typeof price === "number" &&
    price > 0 &&
    typeof analysisPrice === "number" &&
    analysisPrice > 0 &&
    Math.abs((price - analysisPrice) / analysisPrice) > 0.05;
  const analysisAgo = showAnalysisDrift ? humanAgo(analysisTs) : null;

  const in52wRange =
    typeof price === "number" &&
    typeof high52 === "number" &&
    typeof low52 === "number" &&
    high52 > low52
      ? ((price - low52) / (high52 - low52)) * 100
      : null;

  const sectorLine = [sector, industry].filter(Boolean).join(" · ");
  const hasMeta = !!(name || sectorLine || businessModel);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {/* ── Row 1: back arrow · ticker · price · range rail · mkt cap ── */}
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          flexWrap: "wrap",
          gap: 14,
          minWidth: 0,
        }}
      >
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Back"
            title="Back (Esc)"
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 28,
              height: 28,
              padding: 0,
              borderRadius: 6,
              background: "none",
              border: "none",
              color: "var(--muted)",
              cursor: "pointer",
              transition: "background 0.15s, color 0.15s",
              alignSelf: "center",
              flexShrink: 0,
              marginRight: -4,
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.background = "rgba(255,255,255,0.06)";
              e.currentTarget.style.color = "var(--accent, #1A8FD4)";
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background = "none";
              e.currentTarget.style.color = "var(--muted)";
            }}
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden
            >
              <line x1="19" y1="12" x2="5" y2="12" />
              <polyline points="12 19 5 12 12 5" />
            </svg>
          </button>
        )}

        {/* Ticker */}
        <span
          style={{
            fontSize: "1.55rem",
            fontWeight: 800,
            color: "var(--text, #e8eaed)",
            letterSpacing: "-0.02em",
            lineHeight: 1.1,
          }}
        >
          {symbol}
        </span>

        {isEtf && (
          <span
            style={{
              fontSize: "0.58rem",
              fontWeight: 700,
              color: "var(--accent-text, #1A8FD4)",
              background: "rgba(26,143,212,0.12)",
              borderRadius: 4,
              padding: "2px 6px",
              letterSpacing: "0.04em",
            }}
          >
            ETF
          </span>
        )}

        {/* Price + change */}
        {price != null && (
          <span style={{ display: "inline-flex", alignItems: "baseline", gap: 8 }}>
            <span
              style={{
                fontSize: "1.4rem",
                fontWeight: 700,
                color: "var(--text)",
                letterSpacing: "-0.01em",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              ${price.toFixed(2)}
            </span>
            {changePct != null && (
              <span
                style={{ display: "inline-flex", alignItems: "baseline", gap: 4 }}
                title={changeTooltip}
              >
                <span
                  style={{
                    fontSize: "0.85rem",
                    fontWeight: 700,
                    color: changeColor,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {changePct >= 0 ? "+" : ""}
                  {changePct.toFixed(2)}%
                </span>
                {changeLabel && (
                  <span
                    style={{
                      fontSize: "0.6rem",
                      fontWeight: 700,
                      color: "var(--muted)",
                      textTransform: "uppercase",
                      letterSpacing: "0.06em",
                    }}
                  >
                    {changeLabel}
                  </span>
                )}
              </span>
            )}
          </span>
        )}

        {/* 52-week range rail — hidden on mobile (chart conveys the same trend) */}
        {!isMobile && typeof low52 === "number" && typeof high52 === "number" && (
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              minWidth: 150,
              maxWidth: 260,
              flex: "0 1 200px",
            }}
            title={`52-week range: $${low52.toFixed(2)} – $${high52.toFixed(2)}`}
          >
            <span
              style={{
                fontSize: "0.6rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                fontWeight: 600,
              }}
            >
              52w
            </span>
            <span style={{ fontSize: "0.68rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              ${low52.toFixed(0)}
            </span>
            <span
              style={{
                position: "relative",
                flex: 1,
                height: 3,
                background: "var(--border, rgba(255,255,255,0.12))",
                borderRadius: 2,
                minWidth: 40,
              }}
            >
              {in52wRange != null && (
                <span
                  style={{
                    position: "absolute",
                    top: -3,
                    left: `${Math.max(0, Math.min(100, in52wRange))}%`,
                    width: 3,
                    height: 9,
                    background: "var(--text)",
                    borderRadius: 1,
                    transform: "translateX(-50%)",
                  }}
                />
              )}
            </span>
            <span style={{ fontSize: "0.68rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              ${high52.toFixed(0)}
            </span>
          </span>
        )}

        {/* Market cap */}
        {typeof marketCap === "number" && marketCap > 0 && (
          <span style={{ display: "inline-flex", alignItems: "baseline", gap: 6 }}>
            <span
              style={{
                fontSize: "0.6rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                fontWeight: 600,
              }}
            >
              Mkt cap
            </span>
            <span
              style={{
                fontSize: "0.85rem",
                fontWeight: 600,
                color: "var(--text)",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {fmtCC(marketCap)}
            </span>
          </span>
        )}

        {/* Optional drift microcopy (only when live price has diverged >5% from analysis-time price) */}
        {showAnalysisDrift && typeof analysisPrice === "number" && (
          <span
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
            }}
            title="Price captured when the deep-dive analysis ran. Targets and upside shown on this page are computed against the current live price."
          >
            Analyzed at ${analysisPrice.toFixed(2)}
            {analysisAgo ? ` · ${analysisAgo}` : ""}
          </span>
        )}
      </div>

      {/* ── Row 2 (sub-line): company name · sector · industry · model pill ── */}
      {hasMeta && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 8,
            paddingLeft: onClose ? 34 : 0, // align under the ticker, past the arrow
          }}
        >
          {name && (
            <span
              style={{
                fontSize: "0.78rem",
                color: "var(--muted)",
                fontWeight: 500,
                maxWidth: 380,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
              title={name}
            >
              {name}
            </span>
          )}
          {sectorLine && (
            <span
              style={{
                fontSize: "0.7rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
              }}
            >
              {sectorLine}
            </span>
          )}
          {businessModel && (
            <span
              title={
                (businessModelGloss(businessModel) || "") +
                (businessModelGloss(businessModel) ? "\n\n" : "") +
                "Modeling frame — how the Lead Analyst classified this business before building scenarios. Shapes the per-method weights shown in the Valuation tab."
              }
              style={{
                fontSize: "0.62rem",
                fontWeight: 600,
                color: "var(--muted)",
                background: "rgba(255,255,255,0.04)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 4,
                padding: "2px 7px",
                letterSpacing: "0.02em",
                cursor: "help",
              }}
            >
              {prettifyEnum(businessModel)}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
