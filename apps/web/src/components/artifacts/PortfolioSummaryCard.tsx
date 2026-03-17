"use client";

import { useEffect, useState } from "react";
import { portfolioMetrics, portfolioEnrichedHoldings, portfolioHealthCheck } from "@/lib/client";
import type { PortfolioMetricsResponse, EnrichedHolding, PortfolioHealth } from "@/lib/types";

function fmtDollars(v: number | null | undefined): string {
  if (v == null) return "—";
  if (Math.abs(v) >= 1e6) return `$${(v / 1e6).toFixed(2)}M`;
  if (Math.abs(v) >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
  return `$${v.toFixed(2)}`;
}

function fmtPct(v: number | null | undefined): string {
  if (v == null) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}${v.toFixed(1)}%`;
}

function pnlColor(v: number | null | undefined): string {
  if (v == null) return "var(--muted)";
  return v >= 0 ? "var(--tone-good)" : "var(--tone-bad)";
}

export function PortfolioSummaryCard() {
  const [metrics, setMetrics] = useState<PortfolioMetricsResponse | null>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [health, setHealth] = useState<PortfolioHealth | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.allSettled([
      portfolioMetrics(),
      portfolioEnrichedHoldings(),
      portfolioHealthCheck(),
    ]).then(([m, h, hc]) => {
      setMetrics(m.status === "fulfilled" ? m.value : null);
      setHoldings(h.status === "fulfilled" ? (Array.isArray(h.value) ? h.value : (h.value as any)?.holdings || []) : []);
      setHealth(hc.status === "fulfilled" ? hc.value : null);
      setLoading(false);
    });
  }, []);

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading portfolio...</div>;
  }

  if (!metrics) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No portfolio found</div>
        <div style={{ fontSize: "0.88rem" }}>Upload a CSV or connect your brokerage to get started.</div>
      </div>
    );
  }

  const topHoldings = [...holdings]
    .sort((a, b) => (b.mkt_value || 0) - (a.mkt_value || 0))
    .slice(0, 8);

  return (
    <div>
      {/* Summary header */}
      <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
        <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Portfolio overview</div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 16 }}>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Total value</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: "var(--text)" }}>{fmtDollars(metrics.total_value)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Total P&L</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl) }}>{fmtDollars(metrics.total_pnl)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Return</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl_pct) }}>{fmtPct(metrics.total_pnl_pct)}</div>
          </div>
        </div>
        {health && health.alignment_pct != null && (
          <div style={{ marginTop: 16 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.78rem", color: "var(--muted)", marginBottom: 4 }}>
              <span>Portfolio alignment</span>
              <span style={{ color: "var(--text)", fontWeight: 600 }}>{health.alignment_pct.toFixed(0)}%</span>
            </div>
            <div style={{ background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 6, overflow: "hidden" }}>
              <div style={{ width: `${Math.min(health.alignment_pct, 100)}%`, background: "var(--accent)", height: "100%", borderRadius: 6 }} />
            </div>
          </div>
        )}
      </div>

      {/* Top holdings */}
      {topHoldings.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px" }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Top holdings</div>
          {topHoldings.map((h, i) => (
            <div key={h.symbol} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 0", borderBottom: i < topHoldings.length - 1 ? "1px solid var(--border)" : "none" }}>
              <div>
                <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{h.symbol}</div>
                {h.analyst_action && (
                  <div style={{ fontSize: "0.72rem", color: h.analyst_action === "BUY" ? "var(--tone-good)" : h.analyst_action === "SELL" ? "var(--tone-bad)" : "var(--muted)", fontWeight: 600, marginTop: 2 }}>
                    {h.analyst_action}
                  </div>
                )}
              </div>
              <div style={{ textAlign: "right" }}>
                <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{fmtDollars(h.mkt_value)}</div>
                {h.current_weight != null && (
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{(h.current_weight * 100).toFixed(1)}%</div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", padding: "16px 0", lineHeight: 1.5 }}>
        Portfolio data refreshed as of {metrics.as_of || "today"}. Positions are delayed.
      </div>
    </div>
  );
}
