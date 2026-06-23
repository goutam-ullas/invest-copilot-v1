"use client";

import React, { useState, useEffect } from "react";
import { AssumptionSliders } from "./AssumptionSliders";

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

export function CanvasCard({ item, onRemove, onExpand, onAskDawo }: Props) {
  const { symbol, expanded } = item;
  // Hold fetched research in local state rather than mutating the `item` prop
  // (a direct `item.data = r` mutation doesn't reliably re-render and breaks if
  // the parent passes a new item object).
  const [data, setData] = useState<any | null>(item.data);
  const [loading, setLoading] = useState(!item.data);

  useEffect(() => {
    if (data) { setLoading(false); return; }
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const { analystResearch } = await import("@/lib/client");
        const r = await analystResearch(symbol);
        if (!cancelled && r) {
          setData(r);
          setLoading(false);
        }
      } catch {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [symbol, data]);

  const research = data?.research || data || {};
  const verdict = research.analyst_view || research.view;
  const conviction = research.conviction_score ?? research.conviction;
  const price = research.price_snapshot?.price ?? research.current_price;
  const dayPct = research.price_snapshot?.day_change_pct;
  const peFwd = research.pe_fwd ?? research.price_snapshot?.pe_fwd;
  const growth = research.growth_cagr ?? research.revenue_cagr;
  const margin = research.ebitda_margin ?? research.margin;
  const beta = research.price_snapshot?.beta ?? research.beta;
  const targetBase = research.target_base;
  const targetLow = research.target_low;
  const targetHigh = research.target_high;

  const scenarios = research.scenarios || research.scenario_detail?.per_scenario_assumptions || {};
  const baseAssumptions = scenarios.base || {};

  const verdictColor = verdict === "POSITIVE" ? "var(--tone-good)"
    : verdict === "NEGATIVE" ? "var(--tone-bad)"
    : verdict === "NEUTRAL" ? "var(--tone-warn)"
    : "var(--muted)";

  return (
    <div style={{
      background: "var(--card)",
      border: "1px solid var(--border)",
      borderRadius: 8,
      overflow: "hidden",
      transition: "border-color 0.15s",
      gridColumn: expanded ? "1 / -1" : undefined,
    }}
    onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--accent-border)"; }}
    onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border)"; }}
    >
      {/* Header */}
      <div style={{
        display: "flex",
        alignItems: "center",
        padding: "6px 10px",
        gap: 6,
        borderBottom: "1px solid var(--border)",
      }}>
        <span style={{ fontWeight: 700, fontSize: "0.82rem", color: "var(--text)", flex: 1 }}>
          {symbol}
        </span>
        <button type="button" onClick={() => onExpand(item.id)} title={expanded ? "Collapse" : "Expand"} aria-label={expanded ? `Collapse ${symbol} card` : `Expand ${symbol} card`} style={iconBtn}>
          {expanded ? "▾" : "↗"}
        </button>
        <button type="button" onClick={() => onRemove(item.id)} title="Remove" aria-label={`Remove ${symbol} card`} style={iconBtn}>✕</button>
      </div>

      {loading ? (
        <div style={{ padding: "16px 10px", color: "var(--muted)", fontSize: "0.74rem", textAlign: "center" }}>
          Loading {symbol}...
        </div>
      ) : (
        <>
          {/* Price + verdict */}
          <div style={{ padding: "8px 10px 4px", display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            <span className="rd-num" style={{ fontSize: "1.0rem", fontWeight: 700, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
              {price ? `$${price.toLocaleString(undefined, { maximumFractionDigits: 2 })}` : "—"}
            </span>
            {dayPct != null && (
              <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: dayPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%
              </span>
            )}
            {targetBase != null && (
              <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                Target: <span className="rd-num">${typeof targetBase === "number" ? targetBase.toFixed(0) : targetBase}</span>
              </span>
            )}
          </div>

          {/* Verdict */}
          {verdict && (
            <div style={{ padding: "0 10px 6px", display: "flex", alignItems: "center", gap: 6 }}>
              <span style={{ width: 7, height: 7, borderRadius: "50%", background: verdictColor, flexShrink: 0 }} />
              <span style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--text-2)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                {verdict}
              </span>
              {conviction != null && (
                <span className="rd-num" style={{ fontSize: "0.64rem", color: "var(--muted)" }}>{conviction}%</span>
              )}
            </div>
          )}

          {/* Metrics 2×2 */}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", borderTop: "1px solid var(--border)" }}>
            <Cell label="P/E" value={peFwd != null ? peFwd.toFixed(1) : "—"} />
            <Cell label="Growth" value={growth != null ? `${(growth * 100).toFixed(0)}%` : "—"} border="left" />
            <Cell label="Margin" value={margin != null ? `${(margin * 100).toFixed(0)}%` : "—"} border="top" />
            <Cell label="Beta" value={beta != null ? beta.toFixed(2) : "—"} border="both" />
          </div>

          {/* Target range bar */}
          {targetLow != null && targetHigh != null && price != null && (
            <div style={{ padding: "6px 10px", borderTop: "1px solid var(--border)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.58rem", color: "var(--muted)", marginBottom: 3 }}>
                <span>Bear <span className="rd-num">${typeof targetLow === "number" ? targetLow.toFixed(0) : targetLow}</span></span>
                <span>Bull <span className="rd-num">${typeof targetHigh === "number" ? targetHigh.toFixed(0) : targetHigh}</span></span>
              </div>
              <div style={{ height: 4, background: "var(--border)", borderRadius: 2, position: "relative" }}>
                {(() => {
                  const low = typeof targetLow === "number" ? targetLow : 0;
                  const high = typeof targetHigh === "number" ? targetHigh : 0;
                  const range = high - low;
                  if (range <= 0) return null;
                  const pricePct = Math.max(0, Math.min(100, ((price - low) / range) * 100));
                  return (
                    <div style={{
                      position: "absolute",
                      left: `${pricePct}%`,
                      top: -2,
                      width: 8,
                      height: 8,
                      borderRadius: "50%",
                      background: "var(--accent)",
                      transform: "translateX(-50%)",
                    }} title={`Current: $${price.toFixed(0)}`} />
                  );
                })()}
              </div>
            </div>
          )}

          {/* Expanded view: interactive sliders + ask the Analyst */}
          {expanded && (
            <div style={{ padding: "8px 10px", borderTop: "1px solid var(--border)" }}>
              <AssumptionSliders
                symbol={symbol}
                scenario="base"
                defaults={{
                  revenue_growth_cagr: baseAssumptions.growth_cagr ?? growth ?? 0.10,
                  margin_y5: baseAssumptions.margin_y5 ?? margin ?? 0.20,
                  wacc: 0.09 + (baseAssumptions.wacc_risk_premium_bps ?? 0) / 10000,
                  terminal_growth: baseAssumptions.terminal_growth ?? 0.025,
                  exit_multiple: baseAssumptions.forward_pe?.multiple ?? 18,
                }}
                originalPrice={typeof targetBase === "number" ? targetBase : undefined}
              />

              {/* Quick actions */}
              {onAskDawo && (
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 8 }}>
                  {[
                    `Deep dive on ${symbol}`,
                    `Compare ${symbol} to peers`,
                    `What are options saying about ${symbol}?`,
                  ].map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => onAskDawo(q)}
                      style={{
                        padding: "2px 8px",
                        borderRadius: 4,
                        fontSize: "0.64rem",
                        fontWeight: 500,
                        border: "1px solid var(--border-strong)",
                        background: "transparent",
                        color: "var(--muted)",
                        cursor: "pointer",
                        fontFamily: "inherit",
                      }}
                    >
                      {q.length > 30 ? q.slice(0, 28) + "..." : q}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Cell({ label, value, border }: { label: string; value: string; border?: "left" | "top" | "both" }) {
  return (
    <div style={{
      padding: "5px 10px",
      borderLeft: border === "left" || border === "both" ? "1px solid var(--border)" : undefined,
      borderTop: border === "top" || border === "both" ? "1px solid var(--border)" : undefined,
    }}>
      <div style={{ fontSize: "0.56rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {label}
      </div>
      <div className="rd-num" style={{ fontSize: "0.78rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
        {value}
      </div>
    </div>
  );
}

const iconBtn: React.CSSProperties = {
  background: "transparent",
  border: "none",
  color: "var(--muted)",
  cursor: "pointer",
  fontSize: "0.72rem",
  padding: "2px 4px",
  borderRadius: 3,
  lineHeight: 1,
  fontFamily: "inherit",
};
