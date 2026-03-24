"use client";

import { useEffect, useState } from "react";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function StrategyView({ onOpenResearch }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { portfolioStrategy } = await import("@/lib/client");
        const r = await portfolioStrategy();
        if (!cancelled) setStrategy(r);
      } catch (e: any) {
        if (!cancelled) setError(e.message || "Failed to load strategy");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Analyzing your portfolio...</div>;
  if (error) return <div className="screenError">{error}</div>;
  if (!strategy?.ok) return <div className="screenError">Strategy unavailable. {strategy?.error || ""}</div>;

  const { diagnosis, trades, swaps, goal_alignment, trade_sequence, impact, regime, cautions } = strategy;
  const swapsList = swaps || [];

  // Deduplicate: remove trades that conflict with swaps
  const swapSymbols = new Set(swapsList.map((s: any) => s.sell_symbol));
  const tradesList = (trades || []).filter((t: any) => !swapSymbols.has(t.symbol) || t.action === "SWAP");

  // Compute health score (simple: 100 - penalties)
  const hhi = diagnosis?.concentration?.hhi || 0;
  const gapCount = (diagnosis?.sector_gaps || []).length;
  const regimeRisk = (regime || []).filter((r: any) => r.exposure === "high").length;
  const healthScore = Math.max(0, Math.min(100, 100 - (hhi > 2000 ? 30 : hhi > 1500 ? 15 : 0) - gapCount * 5 - regimeRisk * 10));

  return (
    <div className="strategyView">
      {/* Health Score */}
      <div className="strategyHealth">
        <div className="strategyHealthCircle">
          <span className="strategyHealthScore">{healthScore}</span>
          <span className="strategyHealthLabel">/ 100</span>
        </div>
        <div className="strategyHealthText">
          <h1 className="strategyTitle">Portfolio Strategy</h1>
          <p className="strategySubtitle">
            {tradesList.length} recommended trades.
            {impact?.capital_freed ? ` $${Number(impact.capital_freed).toLocaleString(undefined, { maximumFractionDigits: 0 })} freed for redeployment.` : ""}
          </p>
        </div>
      </div>

      {/* Goal Alignment (moved up — tells user WHY) */}
      {(!goal_alignment || goal_alignment.length === 0) && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Goal alignment</h2>
          <div className="todayCard">
            <p className="todayCardDetail">
              Set an investment goal so Dawo can align your strategy to what matters to you — retirement income, capital growth, or wealth preservation.
            </p>
            <a href="/settings" className="todayCardBtn" style={{ display: "inline-block", textDecoration: "none" }}>
              Set goals in Settings →
            </a>
          </div>
        </section>
      )}
      {goal_alignment && goal_alignment.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Goal alignment</h2>
          {goal_alignment.map((ga: any, i: number) => (
            <div key={`ga-top-${i}`} className="goalAlignCard">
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

      {/* Regime Exposure (moved up — context for trades) */}
      {regime && regime.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Regime exposure</h2>
          {regime.map((r: any, i: number) => (
            <div key={`reg-top-${i}`} className={`regimeCard regimeCard${r.exposure}`}>
              <span className="regimeLabel">{r.regime}</span>
              <span className={`regimeBadge regimeBadge${r.exposure}`}>{r.exposure}</span>
              <p className="regimeReason">{r.reason}</p>
              {r.hedge && <p className="regimeHedge">Hedge: {r.hedge}</p>}
            </div>
          ))}
        </section>
      )}

      {/* Trade Sequence (from LLM) */}
      {trade_sequence && trade_sequence.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Recommended sequence</h2>
          <ol className="strategySequence">
            {trade_sequence.map((step: string, i: number) => (
              <li key={i} className="strategySequenceStep">{step}</li>
            ))}
          </ol>
        </section>
      )}

      {/* Swap Recommendations */}
      {swapsList.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Quality upgrades</h2>
          <p className="strategySectionDesc">Replace weaker holdings with higher-conviction alternatives in the same sector.</p>
          {swapsList.map((s: any, i: number) => (
            <div key={i} className="swapCard">
              <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                <span className="swapLabel">Sell</span>
                <span className="swapTicker">{s.sell_symbol}</span>
                <span className="swapConv">Conv {s.sell_conviction}/100</span>
                <span className="swapView">{s.sell_view}</span>
              </div>
              <div className="swapArrow">→</div>
              <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                <span className="swapLabel">Buy</span>
                <span className="swapTicker">{s.buy_symbol}</span>
                <span className="swapConv">Conv {s.buy_conviction}/100</span>
                <span className="swapView">{s.buy_view}</span>
              </div>
              <div className="swapMeta">
                <span>{s.sector}</span>
                <span>${Number(s.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* All Trades */}
      <section className="strategySection">
        <h2 className="strategySectionTitle">All trades</h2>
        {tradesList.map((t: any, i: number) => (
          <div key={i} className={`tradeCard tradeCard${t.action?.replace(/\s/g, "")}`}>
            <div className="tradeCardLeft">
              <span className={`tradeBadge tradeBadge${t.action?.replace(/\s/g, "")}`}>
                {t.action}
              </span>
              <span className="tradeTicker" onClick={() => onOpenResearch(t.swap_to || t.symbol)}>
                {t.action === "SWAP" ? `${t.symbol} → ${t.swap_to}` : t.symbol}
              </span>
            </div>
            <div className="tradeCardRight">
              <span className="tradeWeight">
                {t.current_weight_pct}% → {t.target_weight_pct}%
              </span>
              <span className="tradeDollar">
                ${Number(t.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </span>
            </div>
            <p className="tradeReason">{t.reason}</p>
            <div className="tradeActions">
              <button className="tradeActionBtn tradeActionDone">Mark as done</button>
              <button className="tradeActionBtn tradeActionSkip">Skip</button>
            </div>
          </div>
        ))}
      </section>

      {/* Impact Preview */}
      {impact && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Expected impact</h2>
          <div className="impactGrid">
            <div className="impactItem">
              <span className="impactLabel">Concentration</span>
              <span className="impactValue">{impact.current_hhi} → {impact.estimated_hhi_after}</span>
            </div>
            <div className="impactItem">
              <span className="impactLabel">Capital freed</span>
              <span className="impactValue">${Number(impact.capital_freed || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            </div>
            <div className="impactItem">
              <span className="impactLabel">New positions</span>
              <span className="impactValue">{impact.new_positions || 0}</span>
            </div>
            <div className="impactItem">
              <span className="impactLabel">Sectors filled</span>
              <span className="impactValue">{(impact.gaps_filled || []).join(", ") || "None"}</span>
            </div>
          </div>
        </section>
      )}

      {/* Cautions */}
      {cautions && cautions.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Cautions</h2>
          {cautions.map((c: string, i: number) => (
            <div key={i} className="cautionCard">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
              <span>{c}</span>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
