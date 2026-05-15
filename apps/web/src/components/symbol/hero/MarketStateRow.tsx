"use client";

/**
 * MarketStateRow — second row of the Phase 7.1 hero.
 *
 * Price · day change · 52w range mini-rail · market cap. Every
 * piece is optional: missing fields simply drop out rather than
 * reserving empty slots. Flex-wraps cleanly at narrow widths.
 */

import React from "react";
import { useFormat } from "@/lib/useFormat";
import { useIsMobile } from "@/lib/useIsMobile";

export type MarketStateRowProps = {
  price?: number | null;
  dayChangePct?: number | null;
  /** 2026-05-15 — % return for the user-selected chart range
   *  (1M / 3M / 6M / 1Y / 5Y). When provided and non-null, the
   *  percentage next to the price shows THIS instead of the day
   *  change. Falls back to dayChangePct when null (e.g. when the
   *  price series doesn't have enough history for the window). */
  windowChangePct?: number | null;
  /** Label corresponding to windowChangePct (e.g. "1Y", "3M"). */
  windowLabel?: string | null;
  high52?: number | null;
  low52?: number | null;
  marketCap?: number | null;
  /** Phase 7.24/Bug 2 — price captured when the LA ran. Used to surface
   *  an "analyzed at $X (Nh ago)" microcopy when the live price has
   *  drifted >5% since the analysis. Null = no microcopy. */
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

export function MarketStateRow({
  price,
  dayChangePct,
  windowChangePct,
  windowLabel,
  high52,
  low52,
  marketCap,
  analysisPrice,
  analysisTs,
}: MarketStateRowProps) {
  const { fmtCC } = useFormat();
  const isMobile = useIsMobile();

  // Show "analyzed at" microcopy when the live price has drifted >5% from
  // the price at analysis time. At smaller drifts, the targets are still
  // interpretable against today's price.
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

  // 2026-05-15 — prefer the window-based return (matches the chart's
  // selected range). Fall back to the day's change when the series
  // doesn't have enough history for the window.
  const useWindowReturn =
    windowChangePct != null && Number.isFinite(windowChangePct);
  const changePct: number | null = useWindowReturn
    ? (windowChangePct as number)
    : dayChangePct ?? null;
  const changeLabel: string = useWindowReturn ? (windowLabel || "") : "TODAY";
  const changeTooltip: string = useWindowReturn
    ? `Total return over the last ${windowLabel}. Updates when you change the chart range below.`
    : `Change in stock price since yesterday's close.`;
  const changeColor =
    changePct == null
      ? "var(--muted)"
      : changePct >= 0
      ? "var(--tone-good, #4ade80)"
      : "var(--tone-bad, #f87171)";

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 18,
      }}
    >
      {/* Price + window-or-day change */}
      {(price != null || changePct != null) && (
        <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
          {price != null && (
            <span
              style={{
                fontSize: "1.55rem",
                fontWeight: 700,
                color: "var(--text)",
                letterSpacing: "-0.01em",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              ${price.toFixed(2)}
            </span>
          )}
          {changePct != null && (
            <span
              style={{ display: "inline-flex", alignItems: "baseline", gap: 4 }}
              title={changeTooltip}
            >
              <span
                style={{
                  fontSize: "0.88rem",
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
          {showAnalysisDrift && typeof analysisPrice === "number" && (
            <span
              style={{
                fontSize: "0.66rem",
                color: "var(--muted)",
                fontVariantNumeric: "tabular-nums",
                marginLeft: 6,
              }}
              title="Price captured when the deep-dive analysis ran. Targets and upside shown on this page are computed against the current live price."
            >
              Analyzed at ${analysisPrice.toFixed(2)}
              {analysisAgo ? ` · ${analysisAgo}` : ""}
            </span>
          )}
        </div>
      )}

      {/* 52w range mini-rail — hidden on mobile (price chart conveys the same trend) */}
      {!isMobile && typeof low52 === "number" && typeof high52 === "number" && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            minWidth: 160,
            maxWidth: 280,
            flex: "1 1 200px",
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
          <span
            style={{
              fontSize: "0.68rem",
              color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            ${low52.toFixed(0)}
          </span>
          <div
            style={{
              position: "relative",
              flex: 1,
              height: 3,
              background: "var(--border, rgba(255,255,255,0.12))",
              borderRadius: 2,
            }}
          >
            {in52wRange != null && (
              <div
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
          </div>
          <span
            style={{
              fontSize: "0.68rem",
              color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            ${high52.toFixed(0)}
          </span>
        </div>
      )}

      {/* Market cap */}
      {typeof marketCap === "number" && marketCap > 0 && (
        <div style={{ display: "inline-flex", alignItems: "baseline", gap: 6 }}>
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
              fontSize: "0.88rem",
              fontWeight: 600,
              color: "var(--text)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {fmtCC(marketCap)}
          </span>
        </div>
      )}
    </div>
  );
}
