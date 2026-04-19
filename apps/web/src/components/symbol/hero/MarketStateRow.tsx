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

export type MarketStateRowProps = {
  price?: number | null;
  dayChangePct?: number | null;
  high52?: number | null;
  low52?: number | null;
  marketCap?: number | null;
};

export function MarketStateRow({
  price,
  dayChangePct,
  high52,
  low52,
  marketCap,
}: MarketStateRowProps) {
  const { fmtCC } = useFormat();

  const in52wRange =
    typeof price === "number" &&
    typeof high52 === "number" &&
    typeof low52 === "number" &&
    high52 > low52
      ? ((price - low52) / (high52 - low52)) * 100
      : null;

  const changeColor =
    dayChangePct == null
      ? "var(--muted)"
      : dayChangePct >= 0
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
      {/* Price + day change */}
      {(price != null || dayChangePct != null) && (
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
          {dayChangePct != null && (
            <span
              style={{
                fontSize: "0.88rem",
                fontWeight: 700,
                color: changeColor,
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {dayChangePct >= 0 ? "+" : ""}
              {dayChangePct.toFixed(2)}%
            </span>
          )}
        </div>
      )}

      {/* 52w range mini-rail */}
      {typeof low52 === "number" && typeof high52 === "number" && (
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
