"use client";

/**
 * FootballFieldChart — horizontal valuation-method comparison.
 *
 * Each row is a valuation method (DCF, Segment SOTP, sector P/E,
 * sell-side consensus, etc.) rendered as a range bar (low → high).
 * Vertical line marks current price. Methods sort top-to-bottom by
 * midpoint descending (most bullish on top).
 */

import React from "react";
import { SectionHeader } from "./ScenarioBars";
import { DataGapBand } from "./DataGapBand";
import { useIsMobile } from "@/lib/useIsMobile";

export type FootballFieldMethod = {
  name: string;
  low: number;
  high: number;
  confidence?: "high" | "medium" | "low";
};

export type FootballFieldChartProps = {
  methods: FootballFieldMethod[];
  currentPrice?: number | null;
  onMethodClick?: (method: string) => void;
};

export function FootballFieldChart({ methods, currentPrice, onMethodClick }: FootballFieldChartProps) {
  const isMobile = useIsMobile();
  if (!methods || methods.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Football field" hint="Price ranges by valuation method" />
        <DataGapBand
          title="Football field"
          explains="Parallel bars show the price range each valuation method independently implies (DCF, segment SOTP, sell-side consensus, bull/bear scenarios). Overlap across methods is a conviction signal; wide dispersion flags methodology risk."
          gap="Populates automatically once at least two of target range, sell-side consensus, segment SOTP, or bull/bear scenarios are present."
        />
      </div>
    );
  }

  // Chart domain: pad each end by 5%
  const allPrices = methods.flatMap((m) => [m.low, m.high]).concat(
    typeof currentPrice === "number" ? [currentPrice] : [],
  );
  const minP = Math.min(...allPrices) * 0.94;
  const maxP = Math.max(...allPrices) * 1.06;
  const span = maxP - minP || 1;

  const sorted = [...methods].sort(
    (a, b) => (b.low + b.high) / 2 - (a.low + a.high) / 2,
  );

  const pct = (price: number) => ((price - minP) / span) * 100;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Football field" hint="Price ranges by valuation method" />
      <div
        style={{
          position: "relative",
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          // Clip the "Now" vertical line (top: -200) to the card's
          // bounds. Without overflow:hidden, on charts with fewer than
          // ~6 method rows the line overshoots upward and bleeds into
          // the ScenarioBars chart sitting above this card.
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          gap: 6,
        }}
      >
        {sorted.map((m, i) => (
          <div
            key={i}
            onClick={() => onMethodClick?.(m.name)}
            style={{
              display: isMobile ? "flex" : "grid",
              flexDirection: isMobile ? "column" : undefined,
              gridTemplateColumns: isMobile ? undefined : "140px 1fr 110px",
              gap: isMobile ? 4 : 10,
              alignItems: isMobile ? "stretch" : "center",
              paddingBottom: isMobile ? 6 : 0,
              cursor: onMethodClick ? "pointer" : undefined,
              borderRadius: 4,
              transition: "background 0.1s",
            }}
            onMouseEnter={(e) => { if (onMethodClick) e.currentTarget.style.background = "rgba(26,143,212,0.06)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
          >
            <div
              style={{
                display: isMobile ? "flex" : "block",
                justifyContent: isMobile ? "space-between" : undefined,
                alignItems: isMobile ? "baseline" : undefined,
                gap: isMobile ? 8 : 0,
                fontSize: "0.74rem",
                color: "var(--text)",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
              title={m.name}
            >
              <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{m.name}</span>
              {isMobile && (
                <span
                  className="rd-num"
                  style={{
                    fontSize: "0.66rem",
                    color: "var(--muted)",
                    fontVariantNumeric: "tabular-nums",
                    flexShrink: 0,
                  }}
                >
                  ${m.low.toFixed(0)} – ${m.high.toFixed(0)}
                </span>
              )}
            </div>
            <div style={{ position: "relative", height: 20 }}>
              <div
                style={{
                  position: "absolute",
                  top: 7,
                  left: `${pct(m.low)}%`,
                  width: `${pct(m.high) - pct(m.low)}%`,
                  height: 6,
                  background: "var(--accent, #1A8FD4)",
                  opacity:
                    m.confidence === "high"
                      ? 0.9
                      : m.confidence === "medium"
                      ? 0.6
                      : m.confidence === "low"
                      ? 0.35
                      : 0.7,
                  borderRadius: 3,
                }}
                title={`${m.name}: $${m.low.toFixed(0)}–$${m.high.toFixed(0)}`}
              />
            </div>
            {!isMobile && (
              <div
                className="rd-num"
                style={{
                  fontSize: "0.66rem",
                  color: "var(--muted)",
                  textAlign: "right",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                ${m.low.toFixed(0)} – ${m.high.toFixed(0)}
              </div>
            )}
          </div>
        ))}

        {/* Current price vertical line spans the method rows area */}
        {typeof currentPrice === "number" && (
          <div
            style={{
              position: "absolute",
              top: 14,
              bottom: 14,
              left: `calc(${16}px + 140px + 10px + ${pct(currentPrice)}% * ${(100 - 40) / 100})`,
              // compute absolute px using column offsets — approximate; Now line
              // shifts based on the 1fr midcolumn. For an easier approach, use
              // a wrapper with overflow hidden and position inside it.
              display: "none", // disabled — rendered inline with each row for simplicity
            }}
          />
        )}

        {/* Axis labels + Now marker below the rows */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: isMobile ? "1fr" : "140px 1fr 110px",
            gap: 10,
            marginTop: 4,
            paddingTop: 8,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.08))",
          }}
        >
          {!isMobile && <span />}
          <div style={{ position: "relative", height: 16 }}>
            <span className="rd-num" style={{ position: "absolute", left: 0, fontSize: "0.6rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              ${minP.toFixed(0)}
            </span>
            <span
              className="rd-num"
              style={{
                position: "absolute",
                right: 0,
                fontSize: "0.6rem",
                color: "var(--muted)",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              ${maxP.toFixed(0)}
            </span>
            {typeof currentPrice === "number" && (
              <div
                style={{
                  position: "absolute",
                  left: `${pct(currentPrice)}%`,
                  top: -200, // tall line so it crosses all rows
                  height: 200,
                  width: 1,
                  background: "var(--text, #e8eaed)",
                  pointerEvents: "none",
                  zIndex: 1,
                }}
              />
            )}
            {typeof currentPrice === "number" && (
              <div
                style={{
                  position: "absolute",
                  left: `${pct(currentPrice)}%`,
                  transform: "translateX(-50%)",
                  top: 0,
                  fontSize: "0.64rem",
                  fontWeight: 700,
                  color: "var(--text)",
                  background: "var(--bg, #0a0b0d)",
                  padding: "0 4px",
                  zIndex: 2,
                }}
              >
                Now <span className="rd-num">${currentPrice.toFixed(0)}</span>
              </div>
            )}
          </div>
          {!isMobile && <span />}
        </div>
      </div>
    </div>
  );
}
