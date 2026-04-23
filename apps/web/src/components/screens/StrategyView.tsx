"use client";

import { useEffect, useState } from "react";
import { concentrationLabel } from "@/lib/format";

type Props = {
  onOpenResearch: (symbol: string) => void;
};

export function StrategyView({ onOpenResearch }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showData, setShowData] = useState(false);
  const [expandedInsight, setExpandedInsight] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { portfolioStrategy } = await import("@/lib/client");
        const r = await portfolioStrategy();
        if (!cancelled) setStrategy(r);
      } catch (e: any) {
        if (!cancelled) setError(e.message || "Failed to load");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="screenLoading">Analyzing your portfolio...</div>;
  if (error) return <div className="screenError">{error}</div>;
  if (!strategy?.ok) return <div className="screenError">Analysis unavailable. {strategy?.error || ""}</div>;

  const { diagnosis, trades, swaps, goal_alignment, impact, regime, cautions } = strategy;
  const swapsList = swaps || [];
  const swapSymbols = new Set(swapsList.map((s: any) => s.sell_symbol));
  const tradesList = (trades || []).filter((t: any) => !swapSymbols.has(t.symbol) || t.action === "SWAP");

  const hhi = diagnosis?.concentration?.hhi || 0;
  const topHolding = tradesList.find((t: any) => t.action === "TRIM" && t.current_weight_pct > 15);
  const sectorGaps = diagnosis?.sector_gaps || [];
  const posCount = diagnosis?.position_count || 0;
  const totalValue = diagnosis?.portfolio_value || 0;

  // Split trades into insights by type
  const trimTrades = tradesList.filter((t: any) => t.action === "TRIM");
  const addTrades = tradesList.filter((t: any) => t.action === "ADD MORE");
  const buyTrades = tradesList.filter((t: any) => t.action === "BUY NEW");
  const swapTrades = tradesList.filter((t: any) => t.action === "SWAP");

  const toggleInsight = (id: string) => setExpandedInsight(expandedInsight === id ? null : id);

  return (
    <div className="strategyView">
      {/* ── Portfolio Diagnosis (plain English) ──────────────────── */}
      <section className="strategySection">
        <h1 className="strategyTitle">What Dawo found</h1>
        <div className="diagnosisCard">
          <p className="diagnosisText">
            Your portfolio has <strong>{posCount} positions</strong> worth <strong>${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</strong>.
            {topHolding && (
              <> Your largest position ({topHolding.symbol}) is <strong>{topHolding.current_weight_pct}%</strong> of your portfolio —
              that&apos;s significant single-stock exposure.</>
            )}
            {(() => {
              // Phase 7.35 — single source of truth via concentrationLabel().
              // Was: hhi>1500 fired the prose with hardcoded "very high / high"
              // labels; "moderate" portfolios (Berkshire 1,185) showed nothing.
              // Now: only emits the prose when the band is moderate or worse.
              const band = concentrationLabel(hhi);
              if (band.tone === "good") return null;
              return (
                <> Effective concentration is <strong>{band.label}</strong> (look-through), meaning a few underlying holdings dominate your returns.</>
              );
            })()}
            {sectorGaps.length > 0 && (
              <> You have <strong>no exposure</strong> to {sectorGaps.slice(0, 3).join(", ")}{sectorGaps.length > 3 ? ` and ${sectorGaps.length - 3} other sectors` : ""}.</>
            )}
          </p>

          <button className="diagnosisToggle" onClick={() => setShowData(!showData)}>
            {showData ? "Hide the data ▾" : "Show me the data ▸"}
          </button>

          {showData && (
            <div className="diagnosisData">
              <div className="impactGrid">
                <div className="impactItem">
                  <span className="impactLabel">Effective Concentration (HHI)</span>
                  <span className="impactValue">{hhi || "—"}</span>
                </div>
                <div className="impactItem">
                  <span className="impactLabel">Positions</span>
                  <span className="impactValue">{posCount}</span>
                </div>
                <div className="impactItem">
                  <span className="impactLabel">Missing sectors</span>
                  <span className="impactValue">{sectorGaps.length}</span>
                </div>
                <div className="impactItem">
                  <span className="impactLabel">Top 2 = </span>
                  <span className="impactValue">
                    {trimTrades.slice(0, 2).reduce((s: number, t: any) => s + (t.current_weight_pct || 0), 0).toFixed(0)}%
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* ── Regime Exposure ──────────────────────────────────────── */}
      {regime && regime.length > 0 && regime[0].exposure !== "low" && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Risk exposure</h2>
          {regime.filter((r: any) => r.exposure !== "low").map((r: any, i: number) => (
            <div key={i} className={`regimeCard regimeCard${r.exposure}`}>
              <span className="regimeLabel">{r.regime}</span>
              <span className={`regimeBadge regimeBadge${r.exposure}`}>{r.exposure}</span>
              <p className="regimeReason">{r.reason}</p>
              {r.hedge && <p className="regimeHedge">{r.hedge}</p>}
            </div>
          ))}
        </section>
      )}

      {/* ── Concentration Insights ───────────────────────────────── */}
      {trimTrades.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Concentration insights</h2>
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
                      <button className="insightActionBtn insightActionDone">I did this</button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}

      {/* ── Alternative Ideas (Swaps) ────────────────────────────── */}
      {swapsList.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Alternative ideas</h2>
          <p className="strategySectionDesc">
            Dawo found stocks with higher conviction scores in the same sector as some of your holdings.
            These aren&apos;t recommendations to sell — they&apos;re alternatives worth considering.
          </p>
          {swapsList.map((s: any, i: number) => (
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
                  <div className="swapCard" style={{ margin: "8px 0" }}>
                    <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                      <span className="swapLabel">Current</span>
                      <span className="swapTicker">{s.sell_symbol}</span>
                      <span className="swapConv">Conviction {s.sell_conviction}/100</span>
                      <span className="swapView">{s.sell_view}</span>
                    </div>
                    <div className="swapArrow">vs</div>
                    <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                      <span className="swapLabel">Alternative</span>
                      <span className="swapTicker">{s.buy_symbol}</span>
                      <span className="swapConv">Conviction {s.buy_conviction}/100</span>
                      <span className="swapView">{s.buy_view}</span>
                    </div>
                  </div>
                  <div className="insightActions">
                    <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>
                      Research {s.buy_symbol} ▸
                    </button>
                    <button className="insightActionBtn" onClick={() => onOpenResearch(s.sell_symbol)}>
                      Research {s.sell_symbol} ▸
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </section>
      )}

      {/* ── Opportunities (sector gaps) ──────────────────────────── */}
      {buyTrades.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Sectors you&apos;re missing</h2>
          <p className="strategySectionDesc">
            Your portfolio has no exposure to {sectorGaps.slice(0, 3).join(", ")}.
            Here are stocks in those sectors that score well in Dawo&apos;s analysis — if you&apos;re interested in diversifying.
          </p>
          <div className="opportunityGrid">
            {buyTrades.map((t: any, i: number) => (
              <div key={i} className="opportunityCard" onClick={() => onOpenResearch(t.symbol)}>
                <span className="opportunityTicker">{t.symbol}</span>
                <span className="opportunitySector">{(t.reason || "").replace("fills_", "").replace("_gap", "").replace(/_/g, " ")}</span>
                <span className="opportunityAction">Research ▸</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ── Underweight Holdings ─────────────────────────────────── */}
      {addTrades.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Positions worth growing</h2>
          <p className="strategySectionDesc">
            Based on conviction scores and risk contribution, these holdings could benefit from increased allocation.
          </p>
          {addTrades.slice(0, 5).map((t: any, i: number) => (
            <div key={i} className="insightCard" style={{ cursor: "pointer" }} onClick={() => onOpenResearch(t.symbol)}>
              <div className="insightHeader">
                <div>
                  <span className="insightHeadline">{t.symbol} — currently {t.current_weight_pct}%</span>
                  <span className="insightSub">{t.reason}</span>
                </div>
                <span className="insightExpand">▸</span>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* ── Goal Alignment ───────────────────────────────────────── */}
      {(!goal_alignment || goal_alignment.length === 0) && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Your goals</h2>
          <div className="diagnosisCard">
            <p className="diagnosisText">
              Set an investment goal so Dawo can check whether your portfolio is aligned with what you&apos;re investing for.
            </p>
            <a href="/settings" className="insightActionBtn" style={{ display: "inline-block", textDecoration: "none", marginTop: 8 }}>
              Set goals in Settings ▸
            </a>
          </div>
        </section>
      )}
      {goal_alignment && goal_alignment.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Goal check</h2>
          {goal_alignment.map((ga: any, i: number) => (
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

      {/* ── Cautions ─────────────────────────────────────────────── */}
      {cautions && cautions.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Things to keep in mind</h2>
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
