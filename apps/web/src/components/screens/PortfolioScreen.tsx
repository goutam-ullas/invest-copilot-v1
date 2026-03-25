"use client";

import { useEffect, useState } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings,
  portfolioRiskAnalytics, portfolioXray, portfolioStrategy,
} from "@/lib/client";
import { PerformanceChart } from "@/components/shared/PerformanceChart";
import { SectorChart } from "@/components/shared/SectorChart";
import { HoldingsTable } from "@/components/shared/HoldingsTable";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onAddLot?: (symbol: string) => void;
};

/**
 * PortfolioScreen — 5-10 minute deep review.
 *
 * Part A: "What do I own?" (table stakes — like Yahoo Finance)
 *   - Value header, performance chart, sector donut, holdings table
 * Part B: "What needs attention?" (Dawo's unique value)
 *   - Concentration, forensic flags, risk insights
 * Part C: "What should I consider?" (opportunities)
 *   - Exposure gaps, swap alternatives, goal alignment
 */
export function PortfolioScreen({ onOpenResearch, onAddLot }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<any[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [strategy, setStrategy] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [expandedInsight, setExpandedInsight] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
          portfolioRiskAnalytics().catch(() => null),
          portfolioXray().catch(() => null),
          portfolioStrategy().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setMetrics(results[0].value);
        if (results[1].status === "fulfilled") setHoldings(results[1].value?.holdings || results[1].value || []);
        if (results[2].status === "fulfilled" && results[2].value) setRisk(results[2].value);
        if (results[3].status === "fulfilled" && results[3].value) setXray(results[3].value?.xray || results[3].value);
        if (results[4].status === "fulfilled" && results[4].value) setStrategy(results[4].value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Analyzing your portfolio...</div>;

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
  const totalPnlPct = metrics?.total_pnl_pct || (totalPnl && totalValue ? totalPnl / (totalValue - totalPnl) : 0);
  const concentration = xray?.concentration || {};
  const missingSectors = xray?.missing_sectors || [];

  // Strategy data
  const trades = strategy?.trades || [];
  const swaps = strategy?.swaps || [];
  const cautions = strategy?.cautions || [];
  const goalAlignment = strategy?.goal_alignment || [];
  const sectorGaps = strategy?.diagnosis?.sector_gaps || missingSectors;
  const trimTrades = trades.filter((t: any) => t.action === "TRIM");
  const buyTrades = trades.filter((t: any) => t.action === "BUY NEW");

  // Sector breakdown from enriched holdings
  const sectorEntries: { sector: string; weight: number }[] = [];
  const sectorMap: Record<string, number> = {};
  for (const h of holdings) {
    const s = h.sector || "Unknown";
    sectorMap[s] = (sectorMap[s] || 0) + ((h.current_weight || 0) / 100);
  }
  for (const [sector, weight] of Object.entries(sectorMap)) {
    sectorEntries.push({ sector, weight });
  }

  // Forensic flags
  const forensicHoldings = holdings.filter((h: any) => h.forensic_flag);
  const riskFlags = xray?.risk_flags || [];

  const toggleInsight = (id: string) => setExpandedInsight(expandedInsight === id ? null : id);

  return (
    <div className="portfolioScreen">

      {/* ══════════════════════════════════════════════════════════
          PART A: "WHAT DO I OWN?" (table stakes)
          ══════════════════════════════════════════════════════════ */}

      {/* Value Header */}
      <div className="portfolioValueHeader">
        <span className="portfolioTotalValue">
          ${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}
        </span>
        <div className="portfolioMetricPair">
          <span className="portfolioMetricPairLabel">Unrealized G/L</span>
          <span className={`portfolioMetricPairValue ${totalPnl >= 0 ? "positive" : "negative"}`}>
            {totalPnl >= 0 ? "+" : "-"}${Math.abs(totalPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
            {" "}({totalPnlPct >= 0 ? "+" : ""}{(totalPnlPct * 100).toFixed(1)}%)
          </span>
        </div>
        <div className="portfolioMetricPair">
          <span className="portfolioMetricPairLabel">Positions</span>
          <span className="portfolioMetricPairValue">{holdings.length}</span>
        </div>
        {concentration.hhi && (
          <div className="portfolioMetricPair">
            <span className="portfolioMetricPairLabel">Concentration</span>
            <span className={`portfolioMetricPairValue ${concentration.hhi > 2000 ? "negative" : ""}`}>
              {concentration.hhi > 2500 ? "Very High" : concentration.hhi > 1500 ? "High" : "Moderate"}
            </span>
          </div>
        )}
      </div>

      {/* Performance Chart */}
      <PerformanceChart />

      {/* Sector Allocation */}
      <SectorChart sectors={sectorEntries} missingSectors={missingSectors} />

      {/* Holdings Table */}
      <HoldingsTable
        holdings={holdings}
        onOpenResearch={onOpenResearch}
        onAddLot={onAddLot}
      />

      {/* Risk Analytics Summary */}
      {risk && risk.available && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggleInsight("risk")}>
            Risk Analytics {expandedInsight === "risk" ? "▾" : "▸"}
          </button>
          {expandedInsight === "risk" && (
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
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">Diversification</span>
                <span className={`holdingsInsightValue ${(risk.diversification_ratio || 0) >= 1.2 ? "positive" : ""}`}>
                  {(risk.diversification_ratio || 0).toFixed(2)}x
                </span>
              </div>
              {risk.max_correlated_pair && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Most Correlated</span>
                  <span className="holdingsInsightValue">
                    {risk.max_correlated_pair.pair?.join(" + ")}
                  </span>
                  <span className="holdingsInsightDesc">{((risk.max_correlated_pair.correlation || 0) * 100).toFixed(0)}%</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════
          PART B: "WHAT NEEDS ATTENTION?"
          ══════════════════════════════════════════════════════════ */}
      {(trimTrades.length > 0 || forensicHoldings.length > 0 || riskFlags.length > 0) ? (
        <section className="strategySection">
          <h2 className="strategySectionTitle">
            <span className="todayDot todayDotRed" />
            Needs attention
          </h2>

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

          {forensicHoldings.map((h: any) => (
            <div key={`forensic-${h.symbol}`} className="insightCard" onClick={() => onOpenResearch(h.symbol)}>
              <div className="insightHeader">
                <div>
                  <span className="insightHeadline">{h.symbol} — accounting quality flag</span>
                  <span className="insightSub">{h.forensic_detail || "Forensic check raised a flag — worth investigating"}</span>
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
              <p className="todayCardDetail">All {holdings.length} positions are within normal ranges.</p>
            </div>
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════════════════════
          PART C: "WHAT SHOULD I CONSIDER?"
          ══════════════════════════════════════════════════════════ */}

      {/* Swap Alternatives */}
      {swaps.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Alternatives worth considering</h2>
          <p className="strategySectionDesc">
            Stocks with higher conviction scores in the same sector as some of your holdings.
            Not recommendations to sell — alternatives worth exploring.
          </p>
          {swaps.map((s: any, i: number) => (
            <div key={i} className="insightCard">
              <div className="insightHeader" onClick={() => toggleInsight(`swap-${i}`)}>
                <div>
                  <span className="insightHeadline">{s.buy_symbol} scores higher than {s.sell_symbol} in {s.sector}</span>
                  <span className="insightSub">Conviction: {s.sell_conviction}/100 vs {s.buy_conviction}/100</span>
                </div>
                <span className="insightExpand">{expandedInsight === `swap-${i}` ? "▾" : "▸"}</span>
              </div>
              {expandedInsight === `swap-${i}` && (
                <div className="insightBody">
                  <div className="swapCard">
                    <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                      <span className="swapLabel">Current</span>
                      <span className="swapTicker">{s.sell_symbol}</span>
                      <span className="swapConv">Conv {s.sell_conviction}</span>
                    </div>
                    <div className="swapArrow">vs</div>
                    <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                      <span className="swapLabel">Alternative</span>
                      <span className="swapTicker">{s.buy_symbol}</span>
                      <span className="swapConv">Conv {s.buy_conviction}</span>
                    </div>
                  </div>
                  <div className="insightActions">
                    <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>Research {s.buy_symbol} ▸</button>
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
            <div key={i} className="cautionCard"><span>⚠ {c}</span></div>
          ))}
        </section>
      )}
    </div>
  );
}
