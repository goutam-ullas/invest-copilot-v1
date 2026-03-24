"use client";

import { useEffect, useState } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings,
  portfolioHealthCheck, portfolioRiskAnalytics, portfolioFactorExposure,
} from "@/lib/client";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function HoldingsView({ onOpenResearch }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<any[]>([]);
  const [health, setHealth] = useState<any>(null);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [sortBy, setSortBy] = useState<string>("weight");
  const [showInsights, setShowInsights] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [m, h, hc, ra, fe] = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
          portfolioHealthCheck().catch(() => null),
          portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null),
        ]);
        if (cancelled) return;
        if (m.status === "fulfilled") setMetrics(m.value);
        if (h.status === "fulfilled") {
          const list = h.value?.holdings || h.value || [];
          setHoldings(list);
        }
        if (hc.status === "fulfilled" && hc.value) setHealth(hc.value);
        if (ra.status === "fulfilled" && ra.value) setRisk(ra.value);
        if (fe.status === "fulfilled" && fe.value) setFactors(fe.value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Loading holdings...</div>;

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;

  // Sort holdings
  const sorted = [...holdings].sort((a, b) => {
    if (sortBy === "weight") return (b.current_weight || b.weight || 0) - (a.current_weight || a.weight || 0);
    if (sortBy === "pnl") return (b.unrealized_pnl || b.pnl || 0) - (a.unrealized_pnl || a.pnl || 0);
    if (sortBy === "conviction") return (b.conviction || 0) - (a.conviction || 0);
    return 0;
  });

  // Sector breakdown
  const sectors: Record<string, number> = {};
  for (const h of holdings) {
    const s = h.sector || "Unknown";
    sectors[s] = (sectors[s] || 0) + ((h.current_weight || 0) / 100);
  }
  const sectorEntries = Object.entries(sectors).sort((a, b) => b[1] - a[1]);

  return (
    <div className="holdingsView">
      {/* Metrics Bar */}
      <div className="holdingsMetrics">
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">Total Value</span>
          <span className="holdingsMetricValue">${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
        </div>
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">Positions</span>
          <span className="holdingsMetricValue">{holdings.length}</span>
        </div>
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">P&L</span>
          <span className={`holdingsMetricValue ${(metrics?.pnl || 0) >= 0 ? "positive" : "negative"}`}>
            {(metrics?.pnl || 0) >= 0 ? "+" : ""}${(metrics?.pnl || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
        </div>
      </div>

      {/* Portfolio Insights (collapsible) */}
      <div className="holdingsInsightsToggle">
        <button onClick={() => setShowInsights((p) => !p)} className="holdingsSortBtn holdingsSortActive">
          {showInsights ? "Hide insights ▾" : "Show insights ▸"}
        </button>
      </div>

      {showInsights && (
        <div className="holdingsInsights">
          {/* Risk Metrics */}
          {risk && risk.available && (
            <div className="holdingsInsightRow">
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">1-Day VaR (95%)</span>
                <span className={`holdingsInsightValue ${(risk.portfolio_var_95 || 0) > 0.03 ? "negative" : ""}`}>
                  {((risk.portfolio_var_95 || 0) * 100).toFixed(1)}%
                </span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">Diversification</span>
                <span className="holdingsInsightValue">
                  {(risk.diversification_ratio || 0).toFixed(2)}x
                </span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">Portfolio Beta</span>
                <span className="holdingsInsightValue">
                  {(factors?.beta || factors?.tilts_json?.beta?.portfolio || 1.0).toFixed(2)}
                </span>
              </div>
            </div>
          )}

          {/* Health Checks */}
          {health && health.checks && (
            <div className="holdingsHealthChecks">
              {(health.checks || []).slice(0, 4).map((c: any, i: number) => (
                <div key={i} className={`holdingsHealthItem holdingsHealth${c.status || "info"}`}>
                  <span className="holdingsHealthIcon">
                    {c.status === "pass" ? "✓" : c.status === "warn" ? "⚠" : c.status === "fail" ? "✗" : "•"}
                  </span>
                  <span className="holdingsHealthText">{c.label || c.name}: {c.detail || c.value}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Sector Breakdown */}
      <div className="holdingsSectors">
        <h2 className="holdingsSectorsTitle">Sector allocation</h2>
        <div className="holdingsSectorBar">
          {sectorEntries.map(([sector, weight]) => (
            <div
              key={sector}
              className="holdingsSectorSegment"
              style={{ flex: weight }}
              title={`${sector}: ${(weight * 100).toFixed(1)}%`}
            >
              <span className="holdingsSectorLabel">
                {weight > 0.08 ? `${sector.split(" ")[0]} ${(weight * 100).toFixed(0)}%` : ""}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Sort Controls */}
      <div className="holdingsSort">
        <span className="holdingsSortLabel">Sort by:</span>
        {["weight", "pnl", "conviction"].map((s) => (
          <button
            key={s}
            className={`holdingsSortBtn ${sortBy === s ? "holdingsSortActive" : ""}`}
            onClick={() => setSortBy(s)}
          >
            {s === "weight" ? "Weight" : s === "pnl" ? "P&L" : "Conviction"}
          </button>
        ))}
      </div>

      {/* Holdings Table */}
      <div className="holdingsTable">
        {sorted.map((h: any) => {
          const weight = (h.current_weight || h.weight || 0) / 100; // API returns percentage
          const pnl = h.unrealized_pnl || h.pnl || 0;
          const conviction = h.conviction || 0;
          const action = h.analyst_action || ""; // BUY, SELL, HOLD
          const view = h.analyst_view_raw || h.analyst_view || "";
          const verdictLabel = action === "BUY" ? "BUY MORE" : action === "SELL" ? "TRIM" : action === "HOLD" ? "HOLD" : "";
          const verdictClass = action === "BUY" ? "verdictBuy" : action === "SELL" ? "verdictTrim" : "verdictHold";

          return (
            <div
              key={h.symbol}
              className="holdingsRow"
              onClick={() => onOpenResearch(h.symbol)}
            >
              <div className="holdingsRowLeft">
                <span className="holdingsSymbol">{h.symbol}</span>
                <span className="holdingsName">
                  {h.name || h.company_name || h.sector || ""}
                  {weight > 0.15 && " · High concentration"}
                  {h.forensic_flag && " · Forensic flag"}
                </span>
              </div>
              <div className="holdingsRowCenter">
                <span className="holdingsWeight">{(weight * 100).toFixed(1)}%</span>
                <span className={`holdingsPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                  {pnl >= 0 ? "+" : ""}${Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </span>
              </div>
              <div className="holdingsRowRight">
                {verdictLabel && (
                  <span className={`holdingsVerdict ${verdictClass}`}>
                    {verdictLabel}
                  </span>
                )}
                {conviction > 0 && (
                  <div className="holdingsConvBar">
                    <div className="holdingsConvFill" style={{ width: `${conviction}%` }} />
                    <span className="holdingsConvLabel">{conviction}</span>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
