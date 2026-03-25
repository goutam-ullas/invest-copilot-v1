"use client";

import { useEffect, useState } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings,
  portfolioHealthCheck, portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioPerformance, portfolioStrategy,
} from "@/lib/client";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

/**
 * PortfolioScreen — 5-10 minute deep review.
 *
 * Answers the 3 core questions in order:
 * 1. What do I own? (summary + sector allocation)
 * 2. What needs attention? (concentration, forensic flags, quality issues)
 * 3. What should I consider? (exposure gaps, opportunities)
 * Then: full holdings table with all analytics
 */
export function PortfolioScreen({ onOpenResearch }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<any[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [perf, setPerf] = useState<any>(null);
  const [strategy, setStrategy] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [sortBy, setSortBy] = useState<string>("weight");
  const [expandedSection, setExpandedSection] = useState<string | null>(null);
  const [expandedInsight, setExpandedInsight] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
          portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null),
          portfolioXray().catch(() => null),
          portfolioPerformance().catch(() => null),
          portfolioStrategy().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setMetrics(results[0].value);
        if (results[1].status === "fulfilled") setHoldings(results[1].value?.holdings || results[1].value || []);
        if (results[2].status === "fulfilled" && results[2].value) setRisk(results[2].value);
        if (results[3].status === "fulfilled" && results[3].value) setFactors(results[3].value);
        if (results[4].status === "fulfilled" && results[4].value) setXray(results[4].value?.xray || results[4].value);
        if (results[5].status === "fulfilled" && results[5].value) setPerf(results[5].value);
        if (results[6].status === "fulfilled" && results[6].value) setStrategy(results[6].value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Analyzing your portfolio...</div>;

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
  const riskFlags = xray?.risk_flags || [];
  const concentration = xray?.concentration || {};
  const missingSectors = xray?.missing_sectors || [];
  const factorTilts = factors?.tilts_json || factors || {};
  const beta = factorTilts?.beta?.portfolio || factorTilts?.beta || null;

  // Strategy data
  const trades = strategy?.trades || [];
  const swaps = strategy?.swaps || [];
  const cautions = strategy?.cautions || [];
  const goalAlignment = strategy?.goal_alignment || [];
  const sectorGaps = strategy?.diagnosis?.sector_gaps || missingSectors;
  const trimTrades = trades.filter((t: any) => t.action === "TRIM");
  const buyTrades = trades.filter((t: any) => t.action === "BUY NEW");

  // Sort holdings
  const sorted = [...holdings].sort((a, b) => {
    if (sortBy === "weight") return (b.current_weight || 0) - (a.current_weight || 0);
    if (sortBy === "pnl") return (b.unrealized_pnl || 0) - (a.unrealized_pnl || 0);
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

  // Forensic flags
  const forensicHoldings = holdings.filter((h: any) => h.forensic_flag);

  const toggle = (id: string) => setExpandedSection(expandedSection === id ? null : id);
  const toggleInsight = (id: string) => setExpandedInsight(expandedInsight === id ? null : id);

  return (
    <div className="portfolioScreen">
      {/* ══════════════════════════════════════════════════════════
          SECTION 1: WHAT DO I OWN? (Portfolio Summary)
          ══════════════════════════════════════════════════════════ */}
      <section className="portfolioSummary">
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
            <span className="holdingsMetricLabel">Unrealized P&L</span>
            <span className={`holdingsMetricValue ${totalPnl >= 0 ? "positive" : "negative"}`}>
              {totalPnl >= 0 ? "+" : ""}${Math.abs(totalPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
          </div>
          {beta && (
            <div className="holdingsMetric">
              <span className="holdingsMetricLabel">Portfolio Beta</span>
              <span className="holdingsMetricValue">{Number(beta).toFixed(2)}</span>
            </div>
          )}
        </div>

        {/* Key Facts */}
        <div className="holdingsKeyFacts">
          {concentration.max_single && (
            <span className="holdingsKeyFact">Top holding: <strong>
              {typeof concentration.max_single === "object"
                ? `${concentration.max_single.symbol} (${concentration.max_single.weight > 1 ? concentration.max_single.weight.toFixed(1) : (concentration.max_single.weight * 100).toFixed(1)}%)`
                : String(concentration.max_single)}
            </strong></span>
          )}
          {concentration.hhi && (
            <span className={`holdingsKeyFact ${concentration.hhi > 2000 ? "holdingsKeyFactWarn" : ""}`}>
              Concentration: <strong>{concentration.hhi > 2500 ? "Very high" : concentration.hhi > 1500 ? "High" : "Moderate"}</strong>
            </span>
          )}
          {missingSectors.length > 0 && (
            <span className="holdingsKeyFact">Missing {missingSectors.length} sectors</span>
          )}
        </div>

        {/* Sector Allocation Bar */}
        <div className="holdingsSectors">
          <h3 className="holdingsSectorsTitle">Sector allocation</h3>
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
      </section>

      {/* ══════════════════════════════════════════════════════════
          SECTION 2: WHAT NEEDS ATTENTION?
          ══════════════════════════════════════════════════════════ */}
      {(trimTrades.length > 0 || forensicHoldings.length > 0 || riskFlags.length > 0) ? (
        <section className="strategySection">
          <h2 className="strategySectionTitle">
            <span className="todayDot todayDotRed" />
            Needs attention
          </h2>

          {/* Risk Flags */}
          {riskFlags.length > 0 && (
            <div className="holdingsRiskFlags">
              {riskFlags.slice(0, 4).map((flag: any, i: number) => (
                <div key={i} className={`holdingsRiskFlag holdingsRiskFlag${flag.level || "info"}`}>
                  <span className="holdingsRiskFlagDot" />
                  <span>{typeof flag === "string" ? flag : flag.message || flag.label || JSON.stringify(flag)}</span>
                </div>
              ))}
            </div>
          )}

          {/* Concentration Insights */}
          {trimTrades.map((t: any) => {
            const id = `trim-${t.symbol}`;
            const expanded = expandedInsight === id;
            return (
              <div key={id} className="insightCard">
                <div className="insightHeader" onClick={() => toggleInsight(id)}>
                  <div>
                    <span className="insightHeadline">
                      {t.symbol} is {t.current_weight_pct}% of your portfolio
                    </span>
                    <span className="insightSub">
                      {t.current_weight_pct > 20 ? "Significant single-stock risk" :
                       t.current_weight_pct > 10 ? "Above typical position size" : "Moderate concentration"}
                    </span>
                  </div>
                  <span className="insightExpand">{expanded ? "▾" : "▸"}</span>
                </div>
                {expanded && (
                  <div className="insightBody">
                    <p className="insightDetail">{t.reason}</p>
                    <div className="insightOptions">
                      <p className="insightOptionsTitle">What you could do:</p>
                      <div className="insightOption">
                        <span>Trim to {t.target_weight_pct}%</span>
                        <span className="insightOptionImpact">
                          Frees ${Number(t.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </span>
                      </div>
                      <div className="insightOption">
                        <span>Keep at {t.current_weight_pct}%</span>
                        <span className="insightOptionImpact">Accept concentration risk</span>
                      </div>
                    </div>
                    <div className="insightActions">
                      <button className="insightActionBtn" onClick={() => onOpenResearch(t.symbol)}>
                        Research {t.symbol} ▸
                      </button>
                      <button className="insightActionBtn insightActionDone">I&apos;ll handle this</button>
                      <button className="insightActionBtn insightActionDismiss">Not now</button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          {/* Forensic Flags */}
          {forensicHoldings.map((h: any) => (
            <div key={`forensic-${h.symbol}`} className="insightCard" onClick={() => onOpenResearch(h.symbol)}>
              <div className="insightHeader">
                <div>
                  <span className="insightHeadline">
                    {h.symbol} — accounting quality flag
                  </span>
                  <span className="insightSub">
                    {h.forensic_detail || "Forensic check raised a flag — worth investigating"}
                  </span>
                </div>
                <span className="insightExpand">▸</span>
              </div>
            </div>
          ))}
        </section>
      ) : (
        <section className="strategySection">
          <div className="todayCard todayCardAllClear">
            <div className="todayStatusIcon">✅</div>
            <div>
              <h3 className="todayCardTitle">Nothing needs attention right now</h3>
              <p className="todayCardDetail">
                All {holdings.length} positions are within normal ranges. Dawo monitors them continuously.
              </p>
            </div>
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════════════════════
          SECTION 3: WHAT SHOULD I CONSIDER?
          ══════════════════════════════════════════════════════════ */}

      {/* Alternative Ideas (Swaps) */}
      {swaps.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Alternatives worth considering</h2>
          <p className="strategySectionDesc">
            Dawo found stocks with higher conviction scores in the same sector as some of your holdings.
            These aren&apos;t recommendations to sell — they&apos;re alternatives worth exploring.
          </p>
          {swaps.map((s: any, i: number) => (
            <div key={i} className="insightCard">
              <div className="insightHeader" onClick={() => toggleInsight(`swap-${i}`)}>
                <div>
                  <span className="insightHeadline">
                    {s.buy_symbol} scores higher than {s.sell_symbol} in {s.sector}
                  </span>
                  <span className="insightSub">
                    Conviction: {s.sell_symbol} ({s.sell_conviction}/100) vs {s.buy_symbol} ({s.buy_conviction}/100)
                  </span>
                </div>
                <span className="insightExpand">{expandedInsight === `swap-${i}` ? "▾" : "▸"}</span>
              </div>
              {expandedInsight === `swap-${i}` && (
                <div className="insightBody">
                  <div className="swapCard">
                    <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                      <span className="swapLabel">Current</span>
                      <span className="swapTicker">{s.sell_symbol}</span>
                      <span className="swapConv">Conviction {s.sell_conviction}/100</span>
                    </div>
                    <div className="swapArrow">vs</div>
                    <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                      <span className="swapLabel">Alternative</span>
                      <span className="swapTicker">{s.buy_symbol}</span>
                      <span className="swapConv">Conviction {s.buy_conviction}/100</span>
                    </div>
                  </div>
                  <div className="insightActions">
                    <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>
                      Research {s.buy_symbol} ▸
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </section>
      )}

      {/* Exposure Gaps */}
      {buyTrades.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Sectors you&apos;re missing</h2>
          <p className="strategySectionDesc">
            Your portfolio has no exposure to {sectorGaps.slice(0, 3).join(", ")}
            {sectorGaps.length > 3 ? ` and ${sectorGaps.length - 3} others` : ""}.
            If you&apos;re interested in diversifying, these scored well in Dawo&apos;s analysis.
          </p>
          <div className="opportunityGrid">
            {buyTrades.map((t: any, i: number) => (
              <div key={i} className="opportunityCard" onClick={() => onOpenResearch(t.symbol)}>
                <span className="opportunityTicker">{t.symbol}</span>
                <span className="opportunitySector">
                  {(t.reason || "").replace("fills_", "").replace("_gap", "").replace(/_/g, " ")}
                </span>
                <span className="opportunityAction">Research ▸</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Goal Alignment */}
      {goalAlignment.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Goal check</h2>
          {goalAlignment.map((ga: any, i: number) => (
            <div key={i} className="goalAlignCard">
              <div className="goalAlignHeader">
                <span className="goalAlignName">{ga.goal}</span>
                <span className={`goalAlignScore ${ga.alignment_score >= 70 ? "goalAlignGood" : ga.alignment_score >= 40 ? "goalAlignWarn" : "goalAlignBad"}`}>
                  {ga.alignment_score}/100
                </span>
              </div>
              {(ga.gaps || []).map((gap: any, j: number) => (
                <div key={j} className="goalAlignGap">
                  <span className="goalAlignMetric">{gap.metric}: {gap.current} → {gap.target}</span>
                  <span className="goalAlignFix">{gap.fix}</span>
                </div>
              ))}
            </div>
          ))}
        </section>
      )}

      {/* Cautions */}
      {cautions.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Things to keep in mind</h2>
          {cautions.map((c: string, i: number) => (
            <div key={i} className="cautionCard">
              <span>⚠ {c}</span>
            </div>
          ))}
        </section>
      )}

      {/* ══════════════════════════════════════════════════════════
          SECTION 4: HOLDINGS TABLE (detailed per-position view)
          ══════════════════════════════════════════════════════════ */}
      <section className="strategySection">
        <h2 className="strategySectionTitle">All holdings</h2>

        {/* Expandable Analytics */}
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
              </div>
            )}
          </div>
        )}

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
                  </div>
                )}
                {perf.max_drawdown != null && (
                  <div className="holdingsInsightCard">
                    <span className="holdingsInsightLabel">Max Drawdown</span>
                    <span className={`holdingsInsightValue ${perf.max_drawdown > -0.15 ? "" : "negative"}`}>
                      {(perf.max_drawdown * 100).toFixed(1)}%
                    </span>
                  </div>
                )}
                {perf.volatility != null && (
                  <div className="holdingsInsightCard">
                    <span className="holdingsInsightLabel">Volatility</span>
                    <span className="holdingsInsightValue">
                      {(perf.volatility * 100).toFixed(1)}%
                    </span>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Sort + Holdings Table */}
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
            const action = h.analyst_action || "";
            const verdictLabel = action === "BUY" ? "BUY MORE" : action === "SELL" ? "TRIM" : action === "HOLD" ? "HOLD" : "";
            const verdictClass = action === "BUY" ? "verdictBuy" : action === "SELL" ? "verdictTrim" : "verdictHold";

            return (
              <div key={h.symbol} className="holdingsRow" onClick={() => onOpenResearch(h.symbol)}>
                <div className="holdingsRowLeft">
                  <span className="holdingsSymbol">{h.symbol}</span>
                  <span className="holdingsName">
                    {h.sector || ""}
                    {weight > 0.15 && " · High concentration"}
                    {h.forensic_flag && " · ⚠ Flag"}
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
                    <span className={`holdingsVerdict ${verdictClass}`}>{verdictLabel}</span>
                  )}
                  {conviction > 0 && (
                    <div className="holdingsConvBar">
                      <div className="holdingsConvFill" style={{ width: `${conviction}%` }} />
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
