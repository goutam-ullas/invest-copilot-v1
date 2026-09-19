"use client";

import { useEffect, useState } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings,
  portfolioHealthCheck, portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioPerformance,
} from "@/lib/client";
import { concentrationLabel } from "@/lib/format";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function HoldingsView({ onOpenResearch }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<any[]>([]);
  const [health, setHealth] = useState<any>(null);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [perf, setPerf] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [sortBy, setSortBy] = useState<string>("weight");
  const [expandedSection, setExpandedSection] = useState<string | null>("risk");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
          portfolioHealthCheck().catch(() => null),
          portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null),
          portfolioXray().catch(() => null),
          portfolioPerformance().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setMetrics(results[0].value);
        if (results[1].status === "fulfilled") {
          setHoldings(results[1].value?.holdings || results[1].value || []);
        }
        if (results[2].status === "fulfilled" && results[2].value) setHealth(results[2].value);
        if (results[3].status === "fulfilled" && results[3].value) setRisk(results[3].value);
        if (results[4].status === "fulfilled" && results[4].value) setFactors(results[4].value);
        if (results[5].status === "fulfilled" && results[5].value) setXray(results[5].value?.xray || results[5].value);
        if (results[6].status === "fulfilled" && results[6].value) setPerf(results[6].value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Loading your portfolio...</div>;

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
  const riskFlags = xray?.risk_flags || [];
  const concentration = xray?.concentration || {};
  const sectorWeights = xray?.sector_weights || [];
  const missingSectors = xray?.missing_sectors || [];
  const factorTilts = factors?.tilts_json || factors || {};
  const beta = factorTilts?.beta?.portfolio || factorTilts?.beta || null;

  // Sort holdings
  const sorted = [...holdings].sort((a, b) => {
    if (sortBy === "weight") return (b.current_weight || 0) - (a.current_weight || 0);
    if (sortBy === "pnl") return (b.unrealized_pnl || 0) - (a.unrealized_pnl || 0);
    if (sortBy === "conviction") return (b.conviction || 0) - (a.conviction || 0);
    return 0;
  });

  // Sector breakdown from enriched holdings
  const sectors: Record<string, number> = {};
  for (const h of holdings) {
    const s = h.sector || "Unknown";
    sectors[s] = (sectors[s] || 0) + ((h.current_weight || 0) / 100);
  }
  const sectorEntries = Object.entries(sectors).sort((a, b) => b[1] - a[1]);

  // Forensic flags
  const forensicHoldings = holdings.filter((h: any) => h.forensic_flag);

  const toggle = (id: string) => setExpandedSection(expandedSection === id ? null : id);

  return (
    <div className="holdingsView">
      {/* ── Overview Metrics ──────────────────────────────────────── */}
      <div className="holdingsMetrics">
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">Total Value</span>
          <span className="holdingsMetricValue">${Math.round(totalValue).toLocaleString("en-US")}</span>
        </div>
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">Positions</span>
          <span className="holdingsMetricValue">{holdings.length}</span>
        </div>
        <div className="holdingsMetric">
          <span className="holdingsMetricLabel">Unrealized P&L</span>
          <span className={`holdingsMetricValue ${totalPnl >= 0 ? "positive" : "negative"}`}>
            {totalPnl >= 0 ? "+$" : "-$"}{Math.round(Math.abs(totalPnl)).toLocaleString("en-US")}
          </span>
        </div>
        {beta && (
          <div className="holdingsMetric">
            <span className="holdingsMetricLabel">Portfolio Beta</span>
            <span className="holdingsMetricValue">{Number(beta).toFixed(2)}</span>
          </div>
        )}
      </div>

      {/* ── Key Facts ─────────────────────────────────────────────── */}
      <div className="holdingsKeyFacts">
        {concentration.max_single && (
          <span className="holdingsKeyFact">Top holding: <strong>
            {typeof concentration.max_single === "object"
              ? `${concentration.max_single.symbol} (${concentration.max_single.weight > 1 ? concentration.max_single.weight.toFixed(1) : (concentration.max_single.weight * 100).toFixed(1)}%)`
              : String(concentration.max_single)}
          </strong></span>
        )}
        {concentration.hhi && (() => {
          // Phase 7.35 — single source of truth via concentrationLabel().
          // Was: hardcoded 1500/2500 thresholds with capitalized labels.
          // Capitalize the helper output for the existing visual style.
          const band = concentrationLabel(concentration.hhi);
          if (band.label === "—") return null;
          const labelTitle = band.label.charAt(0).toUpperCase() + band.label.slice(1);
          return (
            <span className={`holdingsKeyFact ${band.tone === "red" ? "holdingsKeyFactWarn" : ""}`}>
              Effective concentration: <strong>{labelTitle}</strong>
            </span>
          );
        })()}
        {missingSectors.length > 0 && (
          <span className="holdingsKeyFact">Missing {missingSectors.length} sectors</span>
        )}
      </div>

      {/* ── Risk Flags ────────────────────────────────────────────── */}
      {riskFlags.length > 0 && (
        <div className="holdingsRiskFlags">
          {riskFlags.slice(0, 4).map((flag: any, i: number) => (
            <div key={i} className={`holdingsRiskFlag holdingsRiskFlag${flag.level || "info"}`}>
              <span className="holdingsRiskFlagDot" />
              <span>{typeof flag === "string" ? flag : flag.message || flag.label || JSON.stringify(flag)}</span>
            </div>
          ))}
          {riskFlags.length > 4 && (
            <span className="holdingsRiskFlagMore">+ {riskFlags.length - 4} more</span>
          )}
        </div>
      )}

      {/* ── Sector Allocation ─────────────────────────────────────── */}
      <div className="holdingsSectors">
        <h2 className="holdingsSectorsTitle">Sector allocation</h2>
        <div className="holdingsSectorBar">
          {sectorEntries.map(([sector, weight]) => (
            <div
              key={sector}
              className={`holdingsSectorSegment ${weight > 0.40 ? "holdingsSectorHigh" : ""}`}
              style={{ flex: weight }}
              title={`${sector}: ${(weight * 100).toFixed(1)}%`}
            >
              <span className="holdingsSectorLabel">
                {weight > 0.08 ? `${sector.split(" ")[0]} ${(weight * 100).toFixed(0)}%` : ""}
              </span>
            </div>
          ))}
        </div>
        {missingSectors.length > 0 && (
          <p className="holdingsMissingSectors">
            No exposure: {missingSectors.slice(0, 5).join(", ")}{missingSectors.length > 5 ? ` +${missingSectors.length - 5} more` : ""}
          </p>
        )}
      </div>

      {/* ── Expandable Analytics Sections ──────────────────────────── */}

      {/* Risk Analytics */}
      {risk && risk.available && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggle("risk")}>
            Risk Analytics {expandedSection === "risk" ? "▾" : "▸"}
          </button>
          {expandedSection === "risk" && (
            <div className="holdingsInsightRow">
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">1-Day VaR (95%)</span>
                <span className={`holdingsInsightValue ${(risk.portfolio_var_95 || 0) > 0.03 ? "negative" : ""}`}>
                  {((risk.portfolio_var_95 || 0) * 100).toFixed(1)}%
                </span>
                <span className="holdingsInsightDesc">Max expected daily loss</span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">CVaR (95%)</span>
                <span className="holdingsInsightValue">
                  {((risk.portfolio_cvar_95 || 0) * 100).toFixed(1)}%
                </span>
                <span className="holdingsInsightDesc">Avg loss on bad days</span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">Diversification</span>
                <span className={`holdingsInsightValue ${(risk.diversification_ratio || 0) >= 1.2 ? "positive" : ""}`}>
                  {(risk.diversification_ratio || 0).toFixed(2)}x
                </span>
                <span className="holdingsInsightDesc">{(risk.diversification_ratio || 0) >= 1.2 ? "Well diversified" : "Could improve"}</span>
              </div>
              {risk.max_correlated_pair && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Most Correlated</span>
                  <span className="holdingsInsightValue">
                    {risk.max_correlated_pair.pair?.join(" + ")}
                  </span>
                  <span className="holdingsInsightDesc">{((risk.max_correlated_pair.correlation || 0) * 100).toFixed(0)}% correlation</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Factor Profile */}
      {factorTilts && Object.keys(factorTilts).length > 0 && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggle("factors")}>
            Factor Profile {expandedSection === "factors" ? "▾" : "▸"}
          </button>
          {expandedSection === "factors" && (
            <div className="holdingsFactors">
              {["momentum", "value", "quality", "growth", "size"].map((f) => {
                const data = factorTilts[f];
                const tilt = typeof data === "object" ? (data?.tilt || data?.portfolio || 0) : (data || 0);
                const absT = Math.abs(Number(tilt));
                return (
                  <div key={f} className="holdingsFactorRow">
                    <span className="holdingsFactorName">{f.charAt(0).toUpperCase() + f.slice(1)}</span>
                    <div className="holdingsFactorBar">
                      <div className="holdingsFactorCenter" />
                      <div
                        className={`holdingsFactorFill ${Number(tilt) >= 0 ? "holdingsFactorPos" : "holdingsFactorNeg"}`}
                        style={{
                          width: `${Math.min(absT * 100, 50)}%`,
                          [Number(tilt) >= 0 ? "left" : "right"]: "50%",
                        }}
                      />
                    </div>
                    <span className={`holdingsFactorValue ${absT > 0.15 ? "holdingsFactorWarn" : ""}`}>
                      {Number(tilt) >= 0 ? "+" : ""}{Number(tilt).toFixed(2)}
                    </span>
                  </div>
                );
              })}
              <p className="holdingsFactorDesc">Factor tilts vs S&P 500. Values near 0 = balanced.</p>
            </div>
          )}
        </div>
      )}

      {/* Performance Snapshot */}
      {perf && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggle("perf")}>
            Performance {expandedSection === "perf" ? "▾" : "▸"}
          </button>
          {expandedSection === "perf" && (
            <div className="holdingsInsightRow">
              {perf.sharpe_ratio != null && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Sharpe Ratio</span>
                  <span className={`holdingsInsightValue ${perf.sharpe_ratio > 0.5 ? "positive" : ""}`}>
                    {Number(perf.sharpe_ratio).toFixed(2)}
                  </span>
                  <span className="holdingsInsightDesc">{perf.sharpe_ratio > 1 ? "Excellent" : perf.sharpe_ratio > 0.5 ? "Good" : "Below avg"}</span>
                </div>
              )}
              {perf.max_drawdown != null && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Max Drawdown</span>
                  <span className={`holdingsInsightValue ${perf.max_drawdown > -0.15 ? "" : "negative"}`}>
                    {(perf.max_drawdown * 100).toFixed(1)}%
                  </span>
                  <span className="holdingsInsightDesc">Worst peak-to-trough</span>
                </div>
              )}
              {perf.volatility != null && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Volatility</span>
                  <span className="holdingsInsightValue">
                    {(perf.volatility * 100).toFixed(1)}%
                  </span>
                  <span className="holdingsInsightDesc">{perf.volatility < 0.20 ? "Low" : perf.volatility < 0.30 ? "Moderate" : "High"}</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Forensic Alerts */}
      {forensicHoldings.length > 0 && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn holdingsExpandBtnWarn" onClick={() => toggle("forensic")}>
            Forensic Alerts ({forensicHoldings.length}) {expandedSection === "forensic" ? "▾" : "▸"}
          </button>
          {expandedSection === "forensic" && (
            <div className="holdingsForensicList">
              {forensicHoldings.map((h: any) => (
                <div key={h.symbol} className="holdingsForensicItem" onClick={() => onOpenResearch(h.symbol)}>
                  <span className="holdingsForensicIcon">⚠</span>
                  <span className="holdingsForensicSymbol">{h.symbol}</span>
                  <span className="holdingsForensicDetail">{h.forensic_detail || "Forensic flag raised"}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ── Holdings Table ─────────────────────────────────────────── */}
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

      <div className="holdingsTable">
        {sorted.map((h: any) => {
          const weight = (h.current_weight || h.weight || 0) / 100;
          const pnl = h.unrealized_pnl || h.pnl || 0;
          const conviction = h.conviction || 0;
          const view = (h.analyst_view_raw || "").toUpperCase();
          const verdictLabel = view === "POSITIVE" ? "MODEL ABOVE PRICE" : view === "NEGATIVE" ? "MODEL BELOW PRICE" : view === "NEUTRAL" ? "NEAR MODEL RANGE" : "";
          const verdictClass = view === "POSITIVE" ? "verdictBuy" : view === "NEGATIVE" ? "verdictTrim" : "verdictHold";

          return (
            <div key={h.symbol} className="holdingsRow" onClick={() => onOpenResearch(h.symbol)}>
              <div className="holdingsRowLeft">
                <span className="holdingsSymbol">{h.symbol}</span>
                <span className="holdingsName">
                  {h.sector || h.name || ""}
                  {weight > 0.15 && " · High concentration"}
                  {h.forensic_flag && " · ⚠ Forensic flag"}
                </span>
              </div>
              <div className="holdingsRowCenter">
                <span className="holdingsWeight">{(weight * 100).toFixed(1)}%</span>
                <span className={`holdingsPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                  {pnl >= 0 ? "+$" : "-$"}{Math.round(Math.abs(pnl)).toLocaleString("en-US")}
                </span>
              </div>
              <div className="holdingsRowRight">
                {verdictLabel && (
                  <span className={`holdingsVerdict ${verdictClass}`}>{verdictLabel}</span>
                )}
                {conviction > 0 && (
                  <div className="holdingsConvBar">
                    <div className="holdingsConvFill" style={{ width: `${conviction}%` }} />
                    <span className="holdingsConvLabel">{conviction}%</span>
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
