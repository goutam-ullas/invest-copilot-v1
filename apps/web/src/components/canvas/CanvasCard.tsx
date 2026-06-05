"use client";

import React, { useState, useEffect } from "react";

type CanvasCardItem = {
  id: string;
  symbol: string;
  source: string;
  data: any | null;
  expanded: boolean;
};

type Props = {
  item: CanvasCardItem;
  onRemove: (id: string) => void;
  onExpand: (id: string) => void;
  onAskDawo?: (text: string) => void;
};

/**
 * CanvasCard — mini Bloomberg-style analysis widget.
 *
 * Minimal black/white aesthetic:
 *   #111 card bg, #1a1a1a border, white text
 *   Only verdict dot gets color (green/amber/red)
 *   Accent blue (#1A8FD4) only for modified/interactive values
 */
export function CanvasCard({ item, onRemove, onExpand, onAskDawo }: Props) {
  const { symbol, data } = item;
  const [loading, setLoading] = useState(!data);

  // Lazy-load analysis data if not present
  useEffect(() => {
    if (data) { setLoading(false); return; }
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const { analystResearch } = await import("@/lib/client");
        const r = await analystResearch(symbol);
        if (!cancelled && r) {
          item.data = r;
          setLoading(false);
        }
      } catch {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [symbol, data, item]);

  const verdict = data?.analyst_view || data?.view;
  const conviction = data?.conviction_score ?? data?.conviction;
  const price = data?.price_snapshot?.price ?? data?.current_price;
  const dayPct = data?.price_snapshot?.day_change_pct;
  const peFwd = data?.pe_fwd ?? data?.price_snapshot?.pe_fwd;
  const growth = data?.growth_cagr ?? data?.revenue_cagr;
  const margin = data?.ebitda_margin ?? data?.margin;
  const beta = data?.price_snapshot?.beta ?? data?.beta;

  const verdictColor = verdict === "POSITIVE" ? "#4ade80"
    : verdict === "NEGATIVE" ? "#f87171"
    : verdict === "NEUTRAL" ? "#fbbf24"
    : "#666";

  return (
    <div style={{
      background: "#111",
      border: "1px solid #1a1a1a",
      borderRadius: 8,
      padding: 0,
      overflow: "hidden",
      transition: "border-color 0.15s",
      cursor: "default",
      minWidth: 0,
    }}
    onMouseEnter={(e) => { (e.currentTarget).style.borderColor = "rgba(26,143,212,0.3)"; }}
    onMouseLeave={(e) => { (e.currentTarget).style.borderColor = "#1a1a1a"; }}
    >
      {/* Header */}
      <div style={{
        display: "flex",
        alignItems: "center",
        padding: "6px 10px",
        gap: 6,
        borderBottom: "1px solid #1a1a1a",
      }}>
        <span style={{ fontWeight: 700, fontSize: "0.82rem", color: "#e0e0e0", flex: 1 }}>
          {symbol}
        </span>
        <button
          type="button"
          onClick={() => onExpand(item.id)}
          title="Expand"
          style={iconBtnStyle}
        >
          ↗
        </button>
        <button
          type="button"
          onClick={() => onRemove(item.id)}
          title="Remove"
          style={iconBtnStyle}
        >
          ✕
        </button>
      </div>

      {loading ? (
        <div style={{ padding: "16px 10px", color: "#444", fontSize: "0.74rem", textAlign: "center" }}>
          Loading...
        </div>
      ) : (
        <>
          {/* Price + verdict */}
          <div style={{ padding: "8px 10px 4px", display: "flex", alignItems: "baseline", gap: 8 }}>
            <span style={{
              fontSize: "1.0rem",
              fontWeight: 700,
              fontVariantNumeric: "tabular-nums",
              color: "#e0e0e0",
            }}>
              {price ? `$${price.toLocaleString(undefined, { maximumFractionDigits: 2 })}` : "—"}
            </span>
            {dayPct != null && (
              <span style={{
                fontSize: "0.72rem",
                fontWeight: 500,
                color: dayPct >= 0 ? "#4ade80" : "#f87171",
              }}>
                {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%
              </span>
            )}
          </div>

          {/* Verdict line */}
          {verdict && (
            <div style={{ padding: "0 10px 6px", display: "flex", alignItems: "center", gap: 6 }}>
              <span style={{
                width: 7, height: 7, borderRadius: "50%",
                background: verdictColor,
                flexShrink: 0,
              }} />
              <span style={{ fontSize: "0.68rem", fontWeight: 600, color: "#999", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                {verdict}
              </span>
              {conviction != null && (
                <span style={{ fontSize: "0.64rem", color: "#666" }}>
                  {conviction}%
                </span>
              )}
            </div>
          )}

          {/* Key metrics 2×2 grid */}
          <div style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            borderTop: "1px solid #1a1a1a",
          }}>
            <MetricCell label="P/E" value={peFwd != null ? peFwd.toFixed(1) : "—"} />
            <MetricCell label="Growth" value={growth != null ? `${(growth * 100).toFixed(0)}%` : "—"} border="left" />
            <MetricCell label="Margin" value={margin != null ? `${(margin * 100).toFixed(0)}%` : "—"} border="top" />
            <MetricCell label="Beta" value={beta != null ? beta.toFixed(2) : "—"} border="both" />
          </div>
        </>
      )}
    </div>
  );
}

function MetricCell({ label, value, border }: { label: string; value: string; border?: "left" | "top" | "both" }) {
  return (
    <div style={{
      padding: "5px 10px",
      borderLeft: border === "left" || border === "both" ? "1px solid #1a1a1a" : undefined,
      borderTop: border === "top" || border === "both" ? "1px solid #1a1a1a" : undefined,
    }}>
      <div style={{ fontSize: "0.56rem", fontWeight: 600, color: "#555", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {label}
      </div>
      <div style={{ fontSize: "0.78rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "#ccc" }}>
        {value}
      </div>
    </div>
  );
}

const iconBtnStyle: React.CSSProperties = {
  background: "transparent",
  border: "none",
  color: "#555",
  cursor: "pointer",
  fontSize: "0.72rem",
  padding: "2px 4px",
  borderRadius: 3,
  lineHeight: 1,
  fontFamily: "inherit",
  transition: "color 0.15s",
};
