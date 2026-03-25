"use client";

import { useEffect, useState } from "react";
import { portfolioStrategy, portfolioXray } from "@/lib/client";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";
import ContributionCard from "@/components/artifacts/ContributionCard";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedItem, setExpandedItem] = useState<string | null>(null);
  const [showHoldTrades, setShowHoldTrades] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioStrategy(),
          portfolioXray().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setStrategy(results[0].value);
        else setError("Failed to load strategy");
        if (results[1].status === "fulfilled" && results[1].value)
          setXray(results[1].value?.xray || results[1].value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const onSymbolClick = (symbol: string) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(symbol);
    else onOpenResearch(symbol);
  };

  const toggle = (id: string) => setExpandedItem(expandedItem === id ? null : id);

  if (loading) return <div className="screenLoading">Building your strategy...</div>;
  if (error || !strategy?.ok) {
    return (
      <div className="screenError">
        {error || strategy?.error || "Unable to generate strategy. Ensure you have a portfolio."}
      </div>
    );
  }

  // ── Extract all data from strategy response ──────────────────────────
  const diagnosis = strategy.diagnosis || {};
  const targetWeights: any[] = strategy.target_weights || [];
  const allTrades: any[] = strategy.trades || [];
  const swaps: any[] = strategy.swaps || [];
  const goalAlignment: any[] = strategy.goal_alignment || [];
  const regime: any[] = strategy.regime || [];
  const cautions: string[] = strategy.cautions || [];
  const impact = strategy.impact || {};

  // Attention: TRIM trades with high weight
  const trimTrades = allTrades.filter((t: any) => t.action === "TRIM");
  const addTrades = allTrades.filter((t: any) => t.action === "ADD MORE");
  const buyTrades = allTrades.filter((t: any) => t.action === "BUY NEW");
  const swapTrades = allTrades.filter((t: any) => t.action === "SWAP");

  // What's working: POSITIVE holdings or targets with upside
  const workingHoldings = targetWeights
    .filter((t: any) => {
      const view = t.analyst_view || "";
      const upside = t.upside_pct || 0;
      return view === "POSITIVE" || (upside > 0.05 && t.current_weight_pct > 0.5);
    })
    .sort((a: any, b: any) => (b.upside_pct || 0) - (a.upside_pct || 0))
    .slice(0, 8);

  // Concentration flags from diagnosis
  const hhi = diagnosis.concentration?.hhi || 0;
  const sectorGaps = diagnosis.sector_gaps || [];
  const posCount = diagnosis.position_count || 0;
  const totalValue = diagnosis.portfolio_value || 0;

  // Risk flags from xray
  const riskFlags = xray?.risk_flags || [];

  // Status
  const hasAttention = trimTrades.length > 0 || riskFlags.length > 0;
  const regimeExposed = regime.filter((r: any) => r.exposure !== "low");

  return (
    <div className="strategyScreenRoot">

      {/* ══════════════════════════════════════════
          1. STATUS BANNER
          ══════════════════════════════════════════ */}
      <section className="strategyBanner">
        {!hasAttention ? (
          <div className="strategyBannerContent strategyBannerClear">
            <span className="strategyBannerIcon">✓</span>
            <div>
              <strong>Portfolio looks healthy</strong>
              <p>No urgent actions needed. {posCount} positions worth ${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}.</p>
            </div>
          </div>
        ) : (
          <div className="strategyBannerContent strategyBannerAttention">
            <span className="strategyBannerIcon">!</span>
            <div>
              <strong>{trimTrades.length + riskFlags.length} {trimTrades.length + riskFlags.length === 1 ? "item needs" : "items need"} attention</strong>
              <p>
                {hhi > 2000 && "High concentration risk. "}
                {sectorGaps.length > 0 && `Missing ${sectorGaps.length} sectors. `}
                Review below and decide what action to take.
              </p>
            </div>
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════
          2. WHAT'S WORKING
          ══════════════════════════════════════════ */}
      {workingHoldings.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">What&apos;s working</h2>
          <p className="strategySectionDesc">Your strongest positions based on valuation and quality analysis.</p>
          <div className="workingGrid">
            {workingHoldings.map((h: any) => (
              <div key={h.symbol} className="workingCard" onClick={() => onSymbolClick(h.symbol)}>
                <div className="workingCardTop">
                  <span className="workingCardSymbol">{h.symbol}</span>
                  {h.upside_pct != null && (
                    <span className="workingCardUpside positive">
                      +{(h.upside_pct * 100).toFixed(0)}% upside
                    </span>
                  )}
                </div>
                <div className="workingCardBottom">
                  <span className="workingCardWeight">{h.current_weight_pct?.toFixed(1)}% of portfolio</span>
                  {h.conviction > 0 && (
                    <span className="workingCardConv">Conv {Math.round(h.conviction)}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════
          3. ATTENTION ITEMS (concentration + risk)
          ══════════════════════════════════════════ */}
      {trimTrades.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Concentration risk</h2>
          {trimTrades.map((t: any) => {
            const id = `trim-${t.symbol}`;
            const expanded = expandedItem === id;
            return (
              <div key={id} className="insightCard attnHigh">
                <div className="insightHeader" onClick={() => toggle(id)}>
                  <div>
                    <span className="insightHeadline">
                      <span className="insightSymbol">{t.symbol}</span> is {t.current_weight_pct?.toFixed(1)}% of your portfolio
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
                    <ExplanationBlock
                      explanation={t.reason}
                      if_act={`Trimming to ${t.target_weight_pct?.toFixed(1)}% frees $${Number(t.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })} for diversification.`}
                      if_ignore={`You accept concentration risk — if ${t.symbol} drops 30%, your portfolio loses ${(t.current_weight_pct * 0.3).toFixed(1)}%.`}
                      uncertainty="medium"
                    />
                    <div className="insightActions">
                      <button className="insightActionBtn" onClick={() => onOpenResearch(t.symbol)}>
                        Research {t.symbol} ▸
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}

      {/* Risk flags from xray */}
      {riskFlags.length > 0 && (
        <div className="holdingsRiskFlags" style={{ margin: "0 0 16px" }}>
          {riskFlags.slice(0, 4).map((flag: any, i: number) => (
            <div key={i} className={`holdingsRiskFlag holdingsRiskFlag${flag.level || "info"}`}>
              <span className="holdingsRiskFlagDot" />
              <span>{typeof flag === "string" ? flag : flag.message || flag.label || JSON.stringify(flag)}</span>
            </div>
          ))}
        </div>
      )}

      {/* ══════════════════════════════════════════
          4. RISK EXPOSURE (regime vulnerability)
          ══════════════════════════════════════════ */}
      {regimeExposed.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Risk exposure</h2>
          {regimeExposed.map((r: any, i: number) => (
            <div key={i} className={`regimeCard regimeCard${r.exposure}`}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontWeight: 600, fontSize: "0.9rem" }}>{r.regime}</span>
                <span className={`regimeBadge regimeBadge${r.exposure}`}>{r.exposure}</span>
              </div>
              <p style={{ fontSize: "0.82rem", color: "var(--muted)", margin: "4px 0 0" }}>{r.reason}</p>
              {r.hedge && <p style={{ fontSize: "0.82rem", color: "var(--accent)", marginTop: 4 }}>Hedge: {r.hedge}</p>}
            </div>
          ))}
        </section>
      )}

      {/* ══════════════════════════════════════════
          5. REBALANCE PLAN
          ══════════════════════════════════════════ */}
      {(addTrades.length > 0 || buyTrades.length > 0 || swapTrades.length > 0) && (
        <section className="strategySection">
          <div className="rebalanceHeader">
            <h2 className="strategySectionTitle">Rebalance plan</h2>
            {impact.capital_freed > 0 && (
              <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                ${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })} available from trims
              </span>
            )}
          </div>

          {/* Add to existing holdings */}
          {addTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupAdd">Add to existing</h3>
              {addTrades.map((t: any) => (
                <StrategyTradeCard key={`add-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}

          {/* New positions */}
          {buyTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupAdd">New positions (fill sector gaps)</h3>
              {buyTrades.map((t: any) => (
                <StrategyTradeCard key={`buy-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}

          {/* Swaps from trades list */}
          {swapTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupReview">Quality upgrades</h3>
              {swapTrades.map((t: any) => (
                <StrategyTradeCard key={`swap-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.swap_to || t.symbol)} />
              ))}
            </div>
          )}
        </section>
      )}

      {/* ══════════════════════════════════════════
          6. QUALITY ALTERNATIVES (swaps)
          ══════════════════════════════════════════ */}
      {swaps.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Alternatives worth considering</h2>
          <p className="strategySectionDesc">
            Higher-conviction stocks in the same sector as some of your holdings.
            Not recommendations to sell — alternatives worth exploring.
          </p>
          {swaps.map((s: any, i: number) => {
            const id = `swap-${i}`;
            const expanded = expandedItem === id;
            return (
              <div key={id} className="insightCard">
                <div className="insightHeader" onClick={() => toggle(id)}>
                  <div>
                    <span className="insightHeadline">
                      {s.buy_symbol} scores higher than {s.sell_symbol} in {s.sector}
                    </span>
                    <span className="insightSub">
                      Conviction: {s.sell_symbol} ({Math.round(s.sell_conviction)}) vs {s.buy_symbol} ({Math.round(s.buy_conviction)})
                    </span>
                  </div>
                  <span className="insightExpand">{expanded ? "▾" : "▸"}</span>
                </div>
                {expanded && (
                  <div className="insightBody">
                    <div className="swapCard">
                      <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                        <span className="swapLabel">Current</span>
                        <span className="swapTicker">{s.sell_symbol}</span>
                        <span className="swapConv">Conv {Math.round(s.sell_conviction)}</span>
                        <span className="swapView">{s.sell_view}</span>
                      </div>
                      <div className="swapArrow">→</div>
                      <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                        <span className="swapLabel">Alternative</span>
                        <span className="swapTicker">{s.buy_symbol}</span>
                        <span className="swapConv">Conv {Math.round(s.buy_conviction)}</span>
                        <span className="swapView">{s.buy_view}</span>
                      </div>
                    </div>
                    <div className="insightActions">
                      <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>
                        Research {s.buy_symbol} ▸
                      </button>
                      <button className="insightActionBtn" onClick={() => onOpenResearch(s.sell_symbol)}>
                        Compare {s.sell_symbol} ▸
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}

      {/* ══════════════════════════════════════════
          7. GOAL PROGRESS
          ══════════════════════════════════════════ */}
      {goalAlignment.length > 0 ? (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Goal progress</h2>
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
      ) : (
        <section className="strategySection">
          <div className="strategyGoalCta">
            <p>Set an investment goal so Dawo can check whether your portfolio is aligned with what you&apos;re investing for.</p>
            <a href="/settings" className="insightActionBtn" style={{ display: "inline-block", textDecoration: "none", marginTop: 8 }}>
              Set goals →
            </a>
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════
          8. PUT MONEY TO WORK
          ══════════════════════════════════════════ */}
      <section className="strategySection">
        <h2 className="strategySectionTitle">Put money to work</h2>
        <ContributionCard />
      </section>

      {/* ══════════════════════════════════════════
          9. CAUTIONS
          ══════════════════════════════════════════ */}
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
    </div>
  );
}

/* ═══════════════════════════════════════════════
   TRADE CARD SUB-COMPONENT
   ═══════════════════════════════════════════════ */

function StrategyTradeCard({ trade, onClick }: { trade: any; onClick: () => void }) {
  const isTrim = trade.action === "TRIM";
  const isBuyNew = trade.action === "BUY NEW";
  const cardClass = isTrim ? "rebalanceCardTrim" : isBuyNew ? "rebalanceCardAdd" : trade.action === "SWAP" ? "rebalanceCardReview" : "rebalanceCardAdd";

  const gapReason = isBuyNew
    ? (trade.reason || "").replace("fills_", "").replace("_gap", "").replace(/_/g, " ")
    : null;

  return (
    <div className={`rebalanceCard ${cardClass}`} onClick={onClick}>
      <div className="rebalanceCardTop">
        <span className="rebalanceCardSymbol">{trade.symbol}</span>
        {trade.action === "SWAP" && trade.swap_to && (
          <span style={{ fontSize: "0.82rem", color: "var(--accent)" }}>→ {trade.swap_to}</span>
        )}
        {trade.dollar_amount != null && (
          <span className={`rebalanceCardDollars ${isTrim ? "negative" : "positive"}`}>
            {isTrim ? "-" : "+"}${Math.abs(trade.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
        )}
      </div>
      <div className="rebalanceCardWeights">
        {trade.current_weight_pct != null && trade.target_weight_pct != null && (
          <span className="rebalanceCardWeight">
            {trade.current_weight_pct.toFixed(1)}% → {trade.target_weight_pct.toFixed(1)}%
          </span>
        )}
        {isBuyNew && gapReason && (
          <span className="rebalanceCardWeight" style={{ textTransform: "capitalize" }}>
            {gapReason}
          </span>
        )}
      </div>
      {trade.reason && !isBuyNew && (
        <p className="rebalanceCardRationale">{trade.reason}</p>
      )}
    </div>
  );
}
