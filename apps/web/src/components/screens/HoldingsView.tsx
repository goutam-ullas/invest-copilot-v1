"use client";

import { useEffect, useState } from "react";
import { portfolioMetrics, portfolioEnrichedHoldings } from "@/lib/client";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function HoldingsView({ onOpenResearch }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [sortBy, setSortBy] = useState<string>("weight");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [m, h] = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
        ]);
        if (cancelled) return;
        if (m.status === "fulfilled") setMetrics(m.value);
        if (h.status === "fulfilled") {
          const list = h.value?.holdings || h.value || [];
          setHoldings(list);
        }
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
    if (sortBy === "weight") return (b.weight || 0) - (a.weight || 0);
    if (sortBy === "pnl") return (b.pnl || 0) - (a.pnl || 0);
    if (sortBy === "conviction") return (b.conviction || 0) - (a.conviction || 0);
    return 0;
  });

  // Sector breakdown
  const sectors: Record<string, number> = {};
  for (const h of holdings) {
    const s = h.sector || "Unknown";
    sectors[s] = (sectors[s] || 0) + (h.weight || 0);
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
          const weight = h.weight || 0;
          const pnl = h.pnl || h.unrealized_pnl || 0;
          const conviction = h.conviction || 0;
          const view = h.analyst_view || h.view || "";
          const verdictClass = view === "POSITIVE" ? "verdictBuy" : view === "NEGATIVE" ? "verdictTrim" : "verdictHold";

          return (
            <div
              key={h.symbol}
              className="holdingsRow"
              onClick={() => onOpenResearch(h.symbol)}
            >
              <div className="holdingsRowLeft">
                <span className="holdingsSymbol">{h.symbol}</span>
                <span className="holdingsName">{h.name || h.company_name || ""}</span>
              </div>
              <div className="holdingsRowCenter">
                <span className="holdingsWeight">{(weight * 100).toFixed(1)}%</span>
                <span className={`holdingsPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                  {pnl >= 0 ? "+" : ""}${Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </span>
              </div>
              <div className="holdingsRowRight">
                {view && (
                  <span className={`holdingsVerdict ${verdictClass}`}>
                    {view === "POSITIVE" ? "BUY MORE" : view === "NEGATIVE" ? "TRIM" : "HOLD"}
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
