"use client";

import { useEffect, useRef, useState } from "react";
import { portfolioStrategy, portfolioXray, fetchGoals } from "@/lib/client";
import type { InvestmentGoal } from "@/lib/types";
import { useChat } from "@/providers/ChatProvider";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";
import { Disclaimer } from "@/components/shared/Disclaimer";
import ContributionCard from "@/components/artifacts/ContributionCard";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
  onOpenGoalForm?: (onSave?: () => void) => void;
};

const NAV_TABS = [
  { key: "assessment", label: "Assessment" },
  { key: "recommendations", label: "Recommendations" },
] as const;

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail, onOpenGoalForm }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedItem, setExpandedItem] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState("diagnosis");
  const [userGoals, setUserGoals] = useState<InvestmentGoal[]>([]);
  const { sendMessage } = useChat();

  // Section refs for scroll tracking
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});
  const navRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioStrategy(),
          portfolioXray().catch(() => null),
          fetchGoals().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setStrategy(results[0].value);
        else setError("Failed to load strategy");
        if (results[1].status === "fulfilled" && results[1].value)
          setXray(results[1].value?.xray || results[1].value);
        if (results[2].status === "fulfilled" && results[2].value)
          setUserGoals(results[2].value?.goals || []);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Intersection observer for active tab tracking
  useEffect(() => {
    const scrollParent = navRef.current?.closest(".contentZone") as HTMLElement | null;
    if (!scrollParent) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const id = entry.target.getAttribute("data-section");
            if (id) setActiveTab(id);
          }
        }
      },
      { root: scrollParent, rootMargin: "-80px 0px -70% 0px", threshold: 0 }
    );
    Object.values(sectionRefs.current).forEach((el) => {
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [strategy]);

  const scrollTo = (key: string) => {
    sectionRefs.current[key]?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const onSymbolClick = (symbol: string) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(symbol);
    else onOpenResearch(symbol);
  };

  const askDawo = (msg: string) => {
    sendMessage(msg);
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

  // ── Extract all data ────────────────────────────────────────────
  const diagnosis = strategy.diagnosis || {};
  const pillarScores = diagnosis.pillar_scores || {};
  const targetWeights: any[] = strategy.target_weights || [];
  const allTrades: any[] = strategy.trades || [];
  const swaps: any[] = strategy.swaps || [];
  const goalAlignment: any[] = strategy.goal_alignment || [];
  const regime: any[] = strategy.regime || [];
  const cautions: string[] = strategy.cautions || [];
  const impact = strategy.impact || {};
  const goals: any[] = diagnosis.goals || [];

  const trimTrades = allTrades.filter((t: any) => t.action === "TRIM");
  const addTrades = allTrades.filter((t: any) => t.action === "ADD MORE");
  const buyTrades = allTrades.filter((t: any) => t.action === "BUY NEW");
  const swapTrades = allTrades.filter((t: any) => t.action === "SWAP");

  // Strong performers: top 3 by weight (biggest positions = most capital at work)
  // Use unrealized_pnl if available, otherwise fall back to weight
  const strongPerformers = [...targetWeights]
    .filter((t: any) => (t.current_weight_pct || 0) > 1)
    .sort((a: any, b: any) => {
      const aPnl = a.unrealized_pnl || 0;
      const bPnl = b.unrealized_pnl || 0;
      if (aPnl > 0 && bPnl > 0) return bPnl - aPnl; // sort by P&L if available
      return (b.current_weight_pct || 0) - (a.current_weight_pct || 0); // fallback: by weight
    })
    .slice(0, 3);

  // Highest upside: top 3 by forward upside where view = POSITIVE (forward-looking)
  const highestUpside = [...targetWeights]
    .filter((t: any) => t.analyst_view === "POSITIVE" && (t.upside_pct || 0) > 0)
    .sort((a: any, b: any) => (b.upside_pct || 0) - (a.upside_pct || 0))
    .slice(0, 3);

  const hhi = diagnosis.concentration?.hhi || 0;
  const sectorGaps = diagnosis.sector_gaps || [];
  const posCount = diagnosis.position_count || 0;
  const totalValue = diagnosis.portfolio_value || 0;
  const riskFlags: any[] = (xray?.risk_flags || []).concat(diagnosis.risk_flags || []);
  const regimeExposed = regime.filter((r: any) => r.exposure !== "low");

  // Attention items: merge trim trades + risk flags, deduplicated by symbol
  const attentionItems: { type: string; label: string; detail: string; symbol?: string; trade?: any }[] = [];
  const seenSymbols = new Set<string>();
  for (const t of trimTrades) {
    seenSymbols.add(t.symbol);
    attentionItems.push({
      type: "concentration",
      label: `${t.symbol} is ${t.current_weight_pct?.toFixed(1)}% of portfolio`,
      detail: t.reason || (t.current_weight_pct > 15 ? "Significant single-stock risk" : "Above typical position size"),
      symbol: t.symbol,
      trade: t,
    });
  }
  for (const flag of riskFlags.slice(0, 4)) {
    const msg = typeof flag === "string" ? flag : flag.message || flag.label || "";
    if (!msg) continue;
    // Skip risk flags that mention symbols already covered by trim trades
    const mentionsSeenSymbol = [...seenSymbols].some(s => msg.includes(s));
    if (mentionsSeenSymbol) continue;
    attentionItems.push({ type: flag.level || "info", label: msg, detail: "" });
  }

  // Composite score
  const composite = pillarScores.composite || 0;

  // All action trades (non-trim) for the Actions section
  const actionTrades = [...swapTrades, ...addTrades, ...buyTrades];

  return (
    <div className="strategyScreenRoot">

      {/* ── STICKY NAV ──────────────────────────────── */}
      <div className="strategyStickyNav" ref={navRef}>
        <div className="strategyNavTabs">
          {NAV_TABS.map((tab) => (
            <button
              key={tab.key}
              className={`strategyNavTab ${activeTab === tab.key ? "strategyNavTabActive" : ""}`}
              onClick={() => scrollTo(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="strategyNavRight">
          {userGoals.length > 0 ? (
            <>
              <span className="strategyGoalPill">
                {userGoals[0].name}
                {userGoals[0].timeline_years > 0 && ` · ${userGoals[0].timeline_years}y`}
              </span>
              <button className="strategyGoalEditBtn" onClick={() => onOpenGoalForm?.(() => { fetchGoals().then(r => setUserGoals(r?.goals || [])).catch(() => {}); })}>Edit</button>
            </>
          ) : (
            <button className="strategyGoalSetBtn" onClick={() => onOpenGoalForm?.(() => { fetchGoals().then(r => setUserGoals(r?.goals || [])).catch(() => {}); })}>
              Set a goal →
            </button>
          )}
          {composite > 0 && (
            <span className="strategyNavHealth">{composite}</span>
          )}
        </div>
      </div>

      <Disclaimer variant="full" />

      {/* ══════════════════════════════════════════════
          DIAGNOSIS SECTION
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="assessment"
        ref={(el) => { sectionRefs.current["diagnosis"] = el; }}
        style={{ scrollMarginTop: 96 }}
      >
        {/* Health score + pillars */}
        <div className="strategyHealthHeader">
          <div className="strategyHealthScore">
            <div className="strategyHealthNumber" style={{ color: composite >= 70 ? "var(--tone-good)" : composite >= 45 ? "var(--tone-warn)" : "var(--tone-bad)" }}>
              {composite}
            </div>
            <div className="strategyHealthLabel">Health score</div>
          </div>
          <div className="strategyPillars">
            {(["concentration", "quality", "risk", "diversification", "goal_alignment"] as const).map((key) => {
              const score = pillarScores[key] || 0;
              const labels: Record<string, string> = {
                concentration: "Concentration",
                quality: "Quality",
                risk: "Risk",
                diversification: "Diversification",
                goal_alignment: "Goal fit",
              };
              const color = score >= 70 ? "var(--tone-good)" : score >= 45 ? "var(--tone-warn)" : "var(--tone-bad)";
              return (
                <div key={key} className="strategyPillar">
                  <div className="strategyPillarBar">
                    <div className="strategyPillarFill" style={{ width: `${score}%`, background: color }} />
                  </div>
                  <div className="strategyPillarMeta">
                    <span className="strategyPillarLabel">{labels[key]}</span>
                    <span className="strategyPillarScore" style={{ color }}>{score}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Portfolio summary line */}
        <p className="strategySectionDesc" style={{ marginTop: 16 }}>
          {posCount} positions worth ${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          {sectorGaps.length > 0 && ` · missing ${sectorGaps.length} sector${sectorGaps.length > 1 ? "s" : ""}`}
        </p>

        {/* Strong performers + Highest upside — side by side */}
        {(strongPerformers.length > 0 || highestUpside.length > 0) && (
          <div className="sideBySideGrid" style={{ marginTop: 20 }}>
            {strongPerformers.length > 0 && (
              <div>
                <h3 className="strategySectionSubtitle">Strong performers</h3>
                <div className="workingGrid">
                  {strongPerformers.map((h: any) => (
                    <div key={h.symbol} className="workingCard" onClick={() => onSymbolClick(h.symbol)}>
                      <div className="workingCardTop">
                        <span className="workingCardSymbol">{h.symbol}</span>
                        <span className="workingCardUpside positive">
                          +${Math.abs(h.unrealized_pnl || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </span>
                      </div>
                      <div className="workingCardBottom">
                        <span className="workingCardWeight">{h.current_weight_pct?.toFixed(1)}%</span>
                        {h.unrealized_pnl_pct != null && (
                          <span className="workingCardConv">+{(h.unrealized_pnl_pct * 100).toFixed(0)}%</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {highestUpside.length > 0 && (
              <div>
                <h3 className="strategySectionSubtitle">Highest upside</h3>
                <div className="workingGrid">
                  {highestUpside.map((h: any) => (
                    <div key={h.symbol} className="workingCard" onClick={() => onSymbolClick(h.symbol)}>
                      <div className="workingCardTop">
                        <span className="workingCardSymbol">{h.symbol}</span>
                        <span className="workingCardUpside positive">
                          +{((h.upside_pct || 0) * 100).toFixed(0)}%
                        </span>
                      </div>
                      <div className="workingCardBottom">
                        {h.conviction > 0 && <span className="workingCardConv">Conv {Math.round(h.conviction)}</span>}
                        {h.industry && <span className="workingCardWeight">{h.industry.split(" ")[0]}</span>}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Attention items */}
        {attentionItems.length > 0 && (
          <div style={{ marginTop: 20 }}>
            <h3 className="strategySectionSubtitle">
              Needs attention <span className="strategyBadgeCount">{attentionItems.length}</span>
            </h3>
            {attentionItems.map((item, i) => {
              const id = `attn-${i}`;
              const expanded = expandedItem === id;
              return (
                <div key={id} className={`insightCard ${item.type === "concentration" ? "attnHigh" : ""}`}>
                  <div className="insightHeader" onClick={() => toggle(id)}>
                    <div>
                      <span className="insightHeadline">
                        {item.label}
                      </span>
                      {item.detail && <span className="insightSub">{item.detail}</span>}
                    </div>
                    <span className="insightExpand">{expanded ? "\u25be" : "\u25b8"}</span>
                  </div>
                  {expanded && item.trade && (
                    <div className="insightBody">
                      <ExplanationBlock
                        explanation={item.trade.reason}
                        if_act={`Trimming to ${item.trade.target_weight_pct?.toFixed(1)}% frees $${Number(item.trade.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })} for diversification.`}
                        if_ignore={`If ${item.symbol} drops 30%, your portfolio loses ${(item.trade.current_weight_pct * 0.3).toFixed(1)}%.`}
                        uncertainty="medium"
                      />
                      <div className="insightActions">
                        <button className="insightActionBtn" onClick={() => onOpenResearch(item.symbol!)}>Research {item.symbol} &#9656;</button>
                        <button className="insightActionBtn strategyAskBtn" onClick={() => askDawo(`Should I trim ${item.symbol} from ${item.trade.current_weight_pct?.toFixed(1)}% to ${item.trade.target_weight_pct?.toFixed(1)}%? ${item.trade.reason || ""}`)}>
                          Ask Dawo
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Regime exposure */}
        {regimeExposed.length > 0 && (
          <div style={{ marginTop: 20 }}>
            <h3 className="strategySectionSubtitle">Macro risk exposure</h3>
            {regimeExposed.map((r: any, i: number) => (
              <div key={i} className={`regimeCard regimeCard${r.exposure}`} onClick={() => toggle(`regime-${i}`)}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontWeight: 600, fontSize: "0.9rem" }}>{r.regime}</span>
                  <span className={`regimeBadge regimeBadge${r.exposure}`}>{r.exposure}</span>
                </div>
                <p style={{ fontSize: "0.82rem", color: "var(--muted)", margin: "4px 0 0" }}>{r.reason}</p>
                {r.hedge && <p style={{ fontSize: "0.82rem", color: "var(--accent)", marginTop: 4 }}>Hedge: {r.hedge}</p>}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════════
          RECOMMENDATIONS — One unified, prioritized list
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="recommendations"
        ref={(el) => { sectionRefs.current["recommendations"] = el; }}
        style={{ scrollMarginTop: 96 }}
      >
        {allTrades.length === 0 && swaps.length === 0 ? (
          <div className="todayCard todayCardAllClear" style={{ marginTop: 8 }}>
            <div className="todayStatusIcon">✓</div>
            <div>
              <h3 className="todayCardTitle">Nothing material to examine</h3>
              <p className="todayCardDetail">Your portfolio has no high-priority research paths right now. Dawo will flag material changes.</p>
            </div>
          </div>
        ) : (
          <>
            <p className="strategySectionDesc" style={{ marginBottom: 16 }}>
              {allTrades.length} research path{allTrades.length !== 1 ? "s" : ""}, ordered by impact.
              {impact.capital_freed > 0 && ` Testing all would show $${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })} of potential capital freed.`}
            </p>

            {/* Priority 1: Reduce concentration */}
            {trimTrades.length > 0 && (
              <div className="recommendationGroup">
                <div className="recommendationGroupHeader">
                  <span className="priorityBadge priorityBadge1">1</span>
                  <div>
                    <h3 className="recommendationGroupTitle">Concentration paths</h3>
                    <p className="recommendationGroupDesc">
                      {trimTrades.length === 1
                        ? `${trimTrades[0].symbol} is ${trimTrades[0].current_weight_pct?.toFixed(0)}% of your portfolio — significant single-stock risk.`
                        : `Your top ${trimTrades.length} positions are overweight. A reduction path shows the single-stock risk change before any action.`}
                    </p>
                  </div>
                </div>
                {trimTrades.map((t: any) => (
                  <StrategyTradeCard key={`trim-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
                ))}
              </div>
            )}

            {/* Priority 2: Quality upgrades (swaps) */}
            {swaps.length > 0 && (
              <div className="recommendationGroup">
                <div className="recommendationGroupHeader">
                  <span className="priorityBadge priorityBadge2">{trimTrades.length > 0 ? 2 : 1}</span>
                  <div>
                    <h3 className="recommendationGroupTitle">Compare holdings</h3>
                    <p className="recommendationGroupDesc">
                      {swaps.length} holding{swaps.length > 1 ? "s have" : " has"} same-sector alternatives with stronger evidence in the current read.
                    </p>
                  </div>
                </div>
                {swaps.map((s: any, i: number) => {
                  const id = `swap-${i}`;
                  const expanded = expandedItem === id;
                  return (
                    <div key={id} className="insightCard">
                      <div className="insightHeader" onClick={() => toggle(id)}>
                        <div>
                          <span className="insightHeadline">
                            Compare {s.buy_symbol} with {s.sell_symbol}
                          </span>
                          <span className="insightSub">
                            {s.sector} · Conv {Math.round(s.sell_conviction)} → {Math.round(s.buy_conviction)}
                          </span>
                        </div>
                        <span className="insightExpand">{expanded ? "\u25be" : "\u25b8"}</span>
                      </div>
                      {expanded && (
                        <div className="insightBody">
                          <div className="swapCard">
                            <div className="swapSide swapSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                              <span className="swapLabel">Current</span>
                              <span className="swapTicker">{s.sell_symbol}</span>
                              <span className="swapConv">Conv {Math.round(s.sell_conviction)}</span>
                            </div>
                            <div className="swapArrow">&rarr;</div>
                            <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                              <span className="swapLabel">Alternative</span>
                              <span className="swapTicker">{s.buy_symbol}</span>
                              <span className="swapConv">Conv {Math.round(s.buy_conviction)}</span>
                            </div>
                          </div>
                          {s.buy_primary_risk && (
                            <p style={{ fontSize: "0.78rem", color: "var(--tone-warn)", margin: "8px 0 0", fontStyle: "italic" }}>
                              Trade-off: {s.buy_primary_risk}
                            </p>
                          )}
                          <div className="insightActions">
                            <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>Research {s.buy_symbol} &#9656;</button>
                            <button className="insightActionBtn" onClick={() => onOpenResearch(s.sell_symbol)}>Compare &#9656;</button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* Priority 3: Fill sector gaps */}
            {buyTrades.length > 0 && (
              <div className="recommendationGroup">
                <div className="recommendationGroupHeader">
                  <span className="priorityBadge priorityBadge3">
                    {(trimTrades.length > 0 ? 1 : 0) + (swaps.length > 0 ? 1 : 0) + 1}
                  </span>
                  <div>
                    <h3 className="recommendationGroupTitle">Fill sector gaps</h3>
                    <p className="recommendationGroupDesc">
                      Missing {sectorGaps.slice(0, 3).join(", ")}{sectorGaps.length > 3 ? ` +${sectorGaps.length - 3} more` : ""}.
                      These scored well and add diversification.
                    </p>
                  </div>
                </div>
                {buyTrades.map((t: any) => (
                  <StrategyTradeCard key={`buy-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
                ))}
              </div>
            )}

            {/* Priority 4: Grow underweight */}
            {addTrades.length > 0 && (
              <div className="recommendationGroup">
                <div className="recommendationGroupHeader">
                  <span className="priorityBadge priorityBadge4">
                    {(trimTrades.length > 0 ? 1 : 0) + (swaps.length > 0 ? 1 : 0) + (buyTrades.length > 0 ? 1 : 0) + 1}
                  </span>
                  <div>
                    <h3 className="recommendationGroupTitle">Grow underweight positions</h3>
                    <p className="recommendationGroupDesc">
                      These holdings score well but are too small to make a difference.
                    </p>
                  </div>
                </div>
                {addTrades.map((t: any) => (
                  <StrategyTradeCard key={`add-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
                ))}
              </div>
            )}

            {/* Impact summary */}
            <div className="strategyImpactBox">
              <h3 className="strategySectionSubtitle" style={{ marginBottom: 12 }}>If you execute all recommendations</h3>
              <div className="strategyImpactGrid">
                <ImpactMetric label="Effective Concentration (HHI)" before={impact.current_hhi} after={impact.estimated_hhi_after} lower />
                <ImpactMetric label="Sectors covered" before={impact.sectors_current} after={impact.sectors_after} suffix="/11" />
                <ImpactMetric label="Trades" before={null} after={impact.trade_count} />
                {impact.capital_freed > 0 && (
                  <ImpactMetric label="Capital freed" before={null} after={`$${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })}`} />
                )}
                {impact.avg_conviction_uplift != null && (
                  <ImpactMetric label="Avg conviction uplift" before={null} after={`+${impact.avg_conviction_uplift}`} />
                )}
              </div>
            </div>
          </>
        )}

        {/* Goal alignment (inline) */}
        {goalAlignment.length > 0 && (
          <div style={{ marginTop: 20 }}>
            <h3 className="strategySectionSubtitle">Goal alignment</h3>
            {goalAlignment.map((ga: any, i: number) => (
              <div key={i} className="goalAlignCard" onClick={() => toggle(`goal-${i}`)} style={{ cursor: "pointer" }}>
                <div className="goalAlignHeader">
                  <span className="goalAlignName">{ga.goal}</span>
                  <span className={`goalAlignScore ${ga.alignment_score >= 70 ? "goalAlignGood" : ga.alignment_score >= 40 ? "goalAlignWarn" : "goalAlignBad"}`}>
                    {ga.alignment_score}/100
                  </span>
                </div>
                {(expandedItem === `goal-${i}` || ga.gaps?.length <= 2) && (ga.gaps || []).map((gap: any, j: number) => (
                  <div key={j} className="goalAlignGap">
                    <span className="goalAlignMetric">{gap.metric}: {typeof gap.current === "number" ? gap.current.toFixed?.(2) ?? gap.current : gap.current} &rarr; {typeof gap.target === "number" ? gap.target.toFixed?.(2) ?? gap.target : gap.target}</span>
                    <span className="goalAlignFix">{gap.fix}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Cautions */}
      {cautions.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Keep in mind</h2>
          {cautions.map((c: string, i: number) => (
            <div key={i} className="cautionCard">
              <span style={{ marginRight: 8 }}>&#9888;&#65039;</span>
              <span>{c}</span>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}

/* ═══════════════════════════════════════════════
   TRADE CARD SUB-COMPONENT (enhanced)
   ═══════════════════════════════════════════════ */

function StrategyTradeCard({ trade, onClick, onAsk }: { trade: any; onClick: () => void; onAsk: (msg: string) => void }) {
  const isTrim = trade.action === "TRIM";
  const isBuyNew = trade.action === "BUY NEW";
  const isSwap = trade.action === "SWAP";
  const cardClass = isTrim ? "rebalanceCardTrim" : isBuyNew ? "rebalanceCardAdd" : isSwap ? "rebalanceCardReview" : "rebalanceCardAdd";

  const gapReason = isBuyNew
    ? (trade.reason || "").replace("fills_", "").replace("_gap", "").replace(/_/g, " ")
    : null;

  return (
    <div className={`rebalanceCard ${cardClass}`}>
      <div className="rebalanceCardTop" onClick={onClick} style={{ cursor: "pointer" }}>
        <span className="rebalanceCardSymbol">{trade.symbol}</span>
        {isSwap && trade.swap_to && (
          <span style={{ fontSize: "0.82rem", color: "var(--accent)" }}>&rarr; {trade.swap_to}</span>
        )}
        {trade.current_weight_pct != null && (
          <span className={`rebalanceCardDollars ${isTrim ? "negative" : "positive"}`}>
            {isTrim ? "Reduce" : isBuyNew ? "Add" : isSwap ? "Consider" : "Increase"}
          </span>
        )}
      </div>
      <div className="rebalanceCardWeights">
        {trade.current_weight_pct != null && trade.target_weight_pct != null && (
          <span className="rebalanceCardWeight">
            {trade.current_weight_pct.toFixed(1)}% &rarr; {trade.target_weight_pct.toFixed(1)}%
          </span>
        )}
        {isBuyNew && gapReason && (
          <span className="rebalanceCardWeight" style={{ textTransform: "capitalize" }}>{gapReason}</span>
        )}
      </div>
      {trade.reason && !isBuyNew && (
        <p className="rebalanceCardRationale">{trade.reason}</p>
      )}
      <div className="rebalanceCardActions">
        <button className="insightActionBtn" onClick={onClick} style={{ fontSize: "0.72rem" }}>
          Research &#9656;
        </button>
        <button className="insightActionBtn strategyAskBtn" onClick={() => onAsk(
          `Tell me more about the recommendation to ${trade.action.toLowerCase()} ${trade.symbol}${trade.swap_to ? ` for ${trade.swap_to}` : ""}. ${trade.reason || ""}`
        )} style={{ fontSize: "0.72rem" }}>
          Ask Dawo
        </button>
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════════════
   IMPACT METRIC — before → after
   ═══════════════════════════════════════════════ */

function ImpactMetric({ label, before, after, lower, suffix }: {
  label: string; before: any; after: any; lower?: boolean; suffix?: string;
}) {
  const improved = before != null && after != null && typeof before === "number" && typeof after === "number"
    ? (lower ? after < before : after > before)
    : null;
  return (
    <div className="strategyImpactMetric">
      <div className="strategyImpactLabel">{label}</div>
      <div className="strategyImpactValues">
        {before != null && (
          <>
            <span className="strategyImpactBefore">{typeof before === "number" ? before.toLocaleString() : before}{suffix || ""}</span>
            <span className="strategyImpactArrow">&rarr;</span>
          </>
        )}
        <span className={`strategyImpactAfter ${improved === true ? "positive" : improved === false ? "negative" : ""}`}>
          {typeof after === "number" ? after.toLocaleString() : after}{suffix || ""}
        </span>
      </div>
    </div>
  );
}
