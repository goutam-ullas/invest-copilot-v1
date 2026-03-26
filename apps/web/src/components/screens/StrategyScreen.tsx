"use client";

import { useEffect, useRef, useState } from "react";
import { portfolioStrategy, portfolioXray, fetchGoals, createGoal, deleteGoal } from "@/lib/client";
import type { InvestmentGoal } from "@/lib/types";
import { useChat } from "@/providers/ChatProvider";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";
import ContributionCard from "@/components/artifacts/ContributionCard";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

const NAV_TABS = [
  { key: "diagnosis", label: "Diagnosis" },
  { key: "plan", label: "Plan" },
  { key: "actions", label: "Actions" },
  { key: "deploy", label: "Deploy" },
] as const;

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedItem, setExpandedItem] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState("diagnosis");
  const [userGoals, setUserGoals] = useState<InvestmentGoal[]>([]);
  const [showGoalForm, setShowGoalForm] = useState(false);
  const [goalName, setGoalName] = useState("");
  const [goalType, setGoalType] = useState("growth");
  const [goalAmount, setGoalAmount] = useState("");
  const [goalTimeline, setGoalTimeline] = useState("");
  const [goalSaving, setGoalSaving] = useState(false);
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
      </div>

      {/* ── GOAL CONTEXT BAR (always visible) ───────── */}
      <div className="strategyGoalBar">
        <div className="strategyGoalBarLeft">
          {userGoals.length > 0 ? (
            <>
              <span className="strategyGoalBarLabel">Goal:</span>
              {userGoals.map((g) => (
                <span key={g.id} className="strategyGoalPill">
                  {g.name}
                  {g.target_amount > 0 && ` · $${(g.target_amount / 1000).toFixed(0)}K`}
                  {g.timeline_years > 0 && ` · ${g.timeline_years}y`}
                </span>
              ))}
              <button className="strategyGoalEditBtn" onClick={() => { setShowGoalForm(true); const g = userGoals[0]; setGoalName(g.name); setGoalType(g.goal_type); setGoalAmount(g.target_amount > 0 ? String(g.target_amount) : ""); setGoalTimeline(g.timeline_years > 0 ? String(g.timeline_years) : ""); }}>Edit</button>
              <button className="strategyGoalDeleteBtn" onClick={async () => { if (userGoals[0]) { await deleteGoal(userGoals[0].id); setUserGoals([]); } }}>×</button>
            </>
          ) : (
            <>
              <span className="strategyGoalBarLabel">Goal:</span>
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Not set</span>
              <button className="strategyGoalSetBtn" onClick={() => setShowGoalForm(!showGoalForm)}>
                Set a goal
              </button>
            </>
          )}
        </div>
        {composite > 0 && (
          <span className="strategyGoalBarScore">
            Health: {composite}/100
          </span>
        )}
      </div>

      {/* ── INLINE GOAL FORM ──────────────────────────── */}
      {showGoalForm && (
        <div className="strategyGoalForm">
          <h4 className="goalFormTitle">What are you investing for?</h4>
          <div className="goalPresets">
            {[
              { key: "growth", label: "Growth", timeline: 10 },
              { key: "income", label: "Income", timeline: 5 },
              { key: "retirement", label: "Retirement", timeline: 20 },
              { key: "house", label: "House", timeline: 5 },
            ].map((p) => (
              <button
                key={p.key}
                className={`goalPresetBtn ${goalType === p.key ? "goalPresetBtnActive" : ""}`}
                onClick={() => { setGoalType(p.key); setGoalName(p.label); if (!goalTimeline) setGoalTimeline(String(p.timeline)); }}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div className="goalFormFields">
            <div className="goalFormField">
              <label className="goalFormLabel">Target amount</label>
              <div className="goalFormInputWrap">
                <span className="goalFormPrefix">$</span>
                <input type="number" className="goalFormInput" placeholder="500,000" value={goalAmount} onChange={(e) => setGoalAmount(e.target.value)} />
              </div>
            </div>
            <div className="goalFormField">
              <label className="goalFormLabel">Timeline</label>
              <div className="goalFormInputWrap">
                <input type="number" className="goalFormInput" placeholder="10" value={goalTimeline} onChange={(e) => setGoalTimeline(e.target.value)} />
                <span className="goalFormSuffix">years</span>
              </div>
            </div>
          </div>
          <div className="goalFormActions">
            <button
              className="goalFormSave"
              disabled={goalSaving || !goalName}
              onClick={async () => {
                setGoalSaving(true);
                try {
                  const result = await createGoal({
                    name: goalName || "Growth",
                    goal_type: goalType,
                    target_amount: parseFloat(goalAmount) || 0,
                    timeline_years: parseFloat(goalTimeline) || 10,
                  });
                  if (result?.ok && result.goal) {
                    setUserGoals([result.goal]);
                    setShowGoalForm(false);
                  }
                } finally { setGoalSaving(false); }
              }}
            >
              {goalSaving ? "Saving..." : "Save goal"}
            </button>
            <button className="goalFormCancel" onClick={() => setShowGoalForm(false)}>Cancel</button>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════
          DIAGNOSIS SECTION
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="diagnosis"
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

        {/* Strong performers (backward-looking: best P&L) */}
        {strongPerformers.length > 0 && (
          <div style={{ marginTop: 20 }}>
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

        {/* Highest upside (forward-looking: best analyst view) */}
        {highestUpside.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <h3 className="strategySectionSubtitle">Highest upside potential</h3>
            <div className="workingGrid">
              {highestUpside.map((h: any) => (
                <div key={h.symbol} className="workingCard" onClick={() => onSymbolClick(h.symbol)}>
                  <div className="workingCardTop">
                    <span className="workingCardSymbol">{h.symbol}</span>
                    <span className="workingCardUpside positive">
                      +{((h.upside_pct || 0) * 100).toFixed(0)}% upside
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
          PLAN SECTION — Strategic options
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="plan"
        ref={(el) => { sectionRefs.current["plan"] = el; }}
        style={{ scrollMarginTop: 96 }}
      >
        <h2 className="strategySectionTitle">Your options</h2>
        {goals.length > 0 && (
          <p className="strategySectionDesc">
            Based on your {goals.map((g: any) => g.name || g.goal_type).join(", ")} goal{goals.length > 1 ? "s" : ""} and current diagnosis:
          </p>
        )}

        {/* Quality swap alternatives */}
        {swaps.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <h3 className="strategySectionSubtitle">Quality upgrades to consider</h3>
            <p className="strategySectionDesc">
              Higher-conviction alternatives in the same sector. Not orders — options worth exploring.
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
                        {s.buy_probability_bull != null && ` · ${Math.round(s.buy_probability_bull * 100)}% bull probability`}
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
                          <span className="swapView">{s.sell_view}</span>
                        </div>
                        <div className="swapArrow">&rarr;</div>
                        <div className="swapSide swapBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                          <span className="swapLabel">Alternative</span>
                          <span className="swapTicker">{s.buy_symbol}</span>
                          <span className="swapConv">Conv {Math.round(s.buy_conviction)}</span>
                          <span className="swapView">{s.buy_view}</span>
                        </div>
                      </div>
                      {s.buy_primary_risk && (
                        <p style={{ fontSize: "0.78rem", color: "var(--tone-warn)", margin: "8px 0 0", fontStyle: "italic" }}>
                          Key risk: {s.buy_primary_risk}
                        </p>
                      )}
                      <div className="insightActions">
                        <button className="insightActionBtn" onClick={() => onOpenResearch(s.buy_symbol)}>Research {s.buy_symbol} &#9656;</button>
                        <button className="insightActionBtn" onClick={() => onOpenResearch(s.sell_symbol)}>Compare {s.sell_symbol} &#9656;</button>
                        <button className="insightActionBtn strategyAskBtn" onClick={() => askDawo(`Compare ${s.sell_symbol} vs ${s.buy_symbol} in ${s.sector}. Why is ${s.buy_symbol} a better fit for my portfolio?`)}>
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

        {/* Goal alignment details */}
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

        {goalAlignment.length === 0 && (
          <div className="strategyGoalCta">
            <p>Set an investment goal so Dawo can align your strategy to what you&apos;re investing for.</p>
            <button className="insightActionBtn" onClick={() => askDawo("Help me set an investment goal for my portfolio")}>
              Set goals with Dawo &rarr;
            </button>
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════════
          ACTIONS SECTION — Specific trades
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="actions"
        ref={(el) => { sectionRefs.current["actions"] = el; }}
        style={{ scrollMarginTop: 96 }}
      >
        <h2 className="strategySectionTitle">Action plan</h2>
        {allTrades.length === 0 ? (
          <p className="strategySectionDesc">No trades recommended right now. Your portfolio is well-positioned.</p>
        ) : (
          <p className="strategySectionDesc">
            {allTrades.length} trade{allTrades.length > 1 ? "s" : ""} recommended
            {impact.capital_freed > 0 && ` · $${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })} freed from trims`}
          </p>
        )}

        {/* Step 1: Trim (if any) */}
        {trimTrades.length > 0 && (
          <div className="rebalanceGroup">
            <h3 className="rebalanceGroupTitle rebalanceGroupTrim">Step 1: Reduce overweight</h3>
            {trimTrades.map((t: any) => (
              <StrategyTradeCard key={`trim-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
            ))}
          </div>
        )}

        {/* Step 2: Swaps */}
        {swapTrades.length > 0 && (
          <div className="rebalanceGroup">
            <h3 className="rebalanceGroupTitle rebalanceGroupReview">Step {trimTrades.length > 0 ? "2" : "1"}: Quality upgrades</h3>
            {swapTrades.map((t: any) => (
              <StrategyTradeCard key={`swap-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.swap_to || t.symbol)} onAsk={askDawo} />
            ))}
          </div>
        )}

        {/* Step 3: Add / Buy new */}
        {(addTrades.length > 0 || buyTrades.length > 0) && (
          <div className="rebalanceGroup">
            <h3 className="rebalanceGroupTitle rebalanceGroupAdd">
              Step {(trimTrades.length > 0 ? 1 : 0) + (swapTrades.length > 0 ? 1 : 0) + 1}: Reinvest &amp; fill gaps
            </h3>
            {addTrades.map((t: any) => (
              <StrategyTradeCard key={`add-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
            ))}
            {buyTrades.map((t: any) => (
              <StrategyTradeCard key={`buy-${t.symbol}`} trade={t} onClick={() => onSymbolClick(t.symbol)} onAsk={askDawo} />
            ))}
          </div>
        )}

        {/* Impact summary — before → after */}
        {allTrades.length > 0 && (
          <div className="strategyImpactBox">
            <h3 className="strategySectionSubtitle" style={{ marginBottom: 12 }}>If you execute this plan</h3>
            <div className="strategyImpactGrid">
              <ImpactMetric label="Concentration (HHI)" before={impact.current_hhi} after={impact.estimated_hhi_after} lower />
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
        )}
      </section>

      {/* ══════════════════════════════════════════════
          DEPLOY SECTION — Put money to work
          ══════════════════════════════════════════════ */}
      <section
        className="strategySection"
        data-section="deploy"
        ref={(el) => { sectionRefs.current["deploy"] = el; }}
        style={{ scrollMarginTop: 96 }}
      >
        <h2 className="strategySectionTitle">Deploy new capital</h2>
        <ContributionCard />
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
        {trade.dollar_amount != null && (
          <span className={`rebalanceCardDollars ${isTrim ? "negative" : "positive"}`}>
            {isTrim ? "-" : "+"}${Math.abs(trade.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}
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
