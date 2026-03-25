"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { portfolioStrategy, portfolioXray, newMoneyAllocation } from "@/lib/client";
import { MetricTile } from "@/components/shared/MetricTile";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

type SectionId = "overview" | "actions" | "opportunities" | "goals";

const SECTIONS: { id: SectionId; label: string }[] = [
  { id: "goals", label: "Goals" },
  { id: "overview", label: "Insights" },
  { id: "opportunities", label: "Opportunities" },
  { id: "actions", label: "Actions" },
];

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<SectionId>("overview");
  const [expandedItem, setExpandedItem] = useState<string | null>(null);
  const [tradeSortKey, setTradeSortKey] = useState<string>("action");
  const [newMoneyAmount, setNewMoneyAmount] = useState<string>("");
  const [newMoneyData, setNewMoneyData] = useState<any>(null);
  const [newMoneyLoading, setNewMoneyLoading] = useState(false);
  const [activeOption, setActiveOption] = useState<string>("A");
  const [goalPickerOpen, setGoalPickerOpen] = useState(false);
  const [selectedGoal, setSelectedGoal] = useState<string | null>(null);

  const overviewRef = useRef<HTMLElement>(null);
  const actionsRef = useRef<HTMLElement>(null);
  const opportunitiesRef = useRef<HTMLElement>(null);
  const goalsRef = useRef<HTMLElement>(null);

  const scrollToSection = (id: SectionId) => {
    const refMap: Record<SectionId, React.RefObject<HTMLElement | null>> = {
      overview: overviewRef, actions: actionsRef,
      opportunities: opportunitiesRef, goals: goalsRef,
    };
    const el = refMap[id].current;
    if (!el) return;
    const scrollParent = el.closest(".contentZone") as HTMLElement | null;
    if (scrollParent) {
      const elRect = el.getBoundingClientRect();
      const parentRect = scrollParent.getBoundingClientRect();
      scrollParent.scrollTo({
        top: scrollParent.scrollTop + (elRect.top - parentRect.top) - 48,
        behavior: "smooth",
      });
    } else {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  // IntersectionObserver for active section tracking
  useEffect(() => {
    const refs = [overviewRef, actionsRef, opportunitiesRef, goalsRef];
    const ids: SectionId[] = ["overview", "actions", "opportunities", "goals"];
    const root = overviewRef.current?.closest(".contentZone") as Element | null;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const idx = refs.findIndex((r) => r.current === entry.target);
            if (idx >= 0) setActiveSection(ids[idx]);
          }
        }
      },
      { root, rootMargin: "-80px 0px -60% 0px", threshold: 0.1 }
    );
    for (const ref of refs) {
      if (ref.current) observer.observe(ref.current);
    }
    return () => observer.disconnect();
  }, [loading]);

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

  const fetchNewMoney = useCallback(async (amount: number) => {
    if (amount < 100) return;
    setNewMoneyLoading(true);
    try {
      const data = await newMoneyAllocation(amount);
      setNewMoneyData(data);
    } catch { /* ignore */ }
    finally { setNewMoneyLoading(false); }
  }, []);

  const onSymbolClick = (symbol: string) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(symbol);
    else onOpenResearch(symbol);
  };

  const toggle = (id: string) => setExpandedItem(expandedItem === id ? null : id);

  if (loading) return <div className="screenLoading">Building your strategy...</div>;
  if (error || !strategy?.ok) {
    return <div className="screenError">{error || strategy?.error || "Unable to generate strategy."}</div>;
  }

  // ── Extract data ──────────────────────────────────────────────────
  const diagnosis = strategy.diagnosis || {};
  const targetWeights: any[] = strategy.target_weights || [];
  const allTrades: any[] = strategy.trades || [];
  const swaps: any[] = strategy.swaps || [];
  const goalAlignment: any[] = strategy.goal_alignment || [];
  const regime: any[] = strategy.regime || [];
  const cautions: string[] = strategy.cautions || [];
  const impact = strategy.impact || {};

  const trimTrades = allTrades.filter((t: any) => t.action === "TRIM");
  const addTrades = allTrades.filter((t: any) => t.action === "ADD MORE" || t.action === "BUY NEW");
  const swapTrades = allTrades.filter((t: any) => t.action === "SWAP");
  const allActionTrades = [...trimTrades, ...addTrades, ...swapTrades];

  const hhi = diagnosis.concentration?.hhi || 0;
  const sectorGaps = diagnosis.sector_gaps || [];
  const regimeExposed = regime.filter((r: any) => r.exposure !== "low");
  const hasAttention = trimTrades.length > 0 || regimeExposed.length > 0;

  // MetricTile status helpers
  const hhiStatus = hhi < 1000 ? "good" as const : hhi < 2000 ? "caution" as const : "concern" as const;
  const swapStatus = swaps.length === 0 ? "good" as const : "caution" as const;
  const regimeStatus = regimeExposed.length === 0 ? "good" as const : regimeExposed.some((r: any) => r.exposure === "high") ? "concern" as const : "caution" as const;
  const overallStatus = !hasAttention ? "good" as const : trimTrades.length > 1 ? "concern" as const : "caution" as const;

  // Trade sort
  const sortedTrades = [...allActionTrades].sort((a, b) => {
    if (tradeSortKey === "action") {
      const order: Record<string, number> = { TRIM: 0, SWAP: 1, "ADD MORE": 2, "BUY NEW": 3 };
      return (order[a.action] || 9) - (order[b.action] || 9);
    }
    if (tradeSortKey === "amount") return Math.abs(b.dollar_amount || 0) - Math.abs(a.dollar_amount || 0);
    if (tradeSortKey === "weight") return Math.abs(b.delta_pct || b.current_weight_pct || 0) - Math.abs(a.delta_pct || a.current_weight_pct || 0);
    return 0;
  });

  return (
    <div className="strategyScreenRoot">
      {/* Sticky section tabs */}
      <nav className="portfolioSectionTabs">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            className={`portfolioSectionTab ${activeSection === s.id ? "portfolioSectionTabActive" : ""}`}
            onClick={() => scrollToSection(s.id)}
          >
            {s.label}
          </button>
        ))}
      </nav>

      {/* ══════════════════════════════════════════
          GOALS (first — sets context for everything below)
          ══════════════════════════════════════════ */}
      <section ref={goalsRef}>
        {goalAlignment.length > 0 ? (
          <div style={{ marginBottom: 24 }}>
            <h3 className="strategySectionLabel">GOAL PROGRESS</h3>
            <div className="healthGrid">
              {goalAlignment.map((ga: any, i: number) => (
                <MetricTile
                  key={i}
                  label={ga.goal}
                  value={`${ga.alignment_score}/100`}
                  status={ga.alignment_score >= 70 ? "good" : ga.alignment_score >= 40 ? "caution" : "concern"}
                  statusLabel={ga.alignment_score >= 70 ? "On track" : ga.alignment_score >= 40 ? "Needs adjustment" : "Off track"}
                  explanation={(ga.gaps || []).map((g: any) => `${g.metric}: ${g.current} → ${g.target}`).join(". ") || "Goal alignment analysis."}
                />
              ))}
            </div>
          </div>
        ) : (
          <div style={{ marginBottom: 16 }}>
            <h3 className="strategySectionLabel">GOALS</h3>
            {!goalPickerOpen && !selectedGoal ? (
              <div className="metricTile metricTile--caution" style={{ padding: 16 }}>
                <p className="metricTileExplain" style={{ marginBottom: 10 }}>
                  Set an investment goal so Dawo can personalize your strategy.
                </p>
                <button className="insightActionBtn" onClick={() => setGoalPickerOpen(true)}>
                  Set a goal →
                </button>
              </div>
            ) : goalPickerOpen && !selectedGoal ? (
              <div className="goalPickerGrid">
                {[
                  { id: "growth", label: "Growth", desc: "Maximize long-term returns" },
                  { id: "income", label: "Income", desc: "Generate steady cash flow" },
                  { id: "retirement", label: "Retirement", desc: "Build a nest egg for later" },
                  { id: "preserve", label: "Preserve", desc: "Protect what I have" },
                ].map((g) => (
                  <button key={g.id} className="goalPickerCard" onClick={() => { setSelectedGoal(g.id); setGoalPickerOpen(false); }}>
                    <span className="goalPickerLabel">{g.label}</span>
                    <span className="goalPickerDesc">{g.desc}</span>
                  </button>
                ))}
              </div>
            ) : (
              <div className="metricTile metricTile--good" style={{ padding: 16 }}>
                <div className="metricTileHeader" style={{ justifyContent: "space-between" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span className="metricTileDot metricTileDot--good" />
                    <span className="metricTileLabel">Goal</span>
                  </div>
                  <button
                    style={{ background: "none", border: "none", color: "var(--accent)", cursor: "pointer", fontSize: "0.75rem" }}
                    onClick={() => { setSelectedGoal(null); setGoalPickerOpen(true); }}
                  >
                    Change
                  </button>
                </div>
                <div className="metricTileValue" style={{ textTransform: "capitalize" }}>{selectedGoal}</div>
                <p className="metricTileExplain">Strategy recommendations are tailored to this objective.</p>
              </div>
            )}
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════
          INSIGHTS (was OVERVIEW)
          ══════════════════════════════════════════ */}
      <section ref={overviewRef}>
        <div className="healthGrid">
          <MetricTile
            label="Concentration"
            value={`HHI: ${hhi.toLocaleString()}`}
            status={hhiStatus}
            statusLabel={hhi > 2500 ? "Very concentrated" : hhi > 1500 ? "Concentrated" : hhi > 1000 ? "Moderate" : "Well diversified"}
            benchmark="S&P 500: ~50"
            explanation={trimTrades.length > 0
              ? `Top position: ${trimTrades[0].symbol} at ${trimTrades[0].current_weight_pct?.toFixed(1)}%. Top 2 positions are ${trimTrades.slice(0, 2).reduce((s: number, t: any) => s + (t.current_weight_pct || 0), 0).toFixed(0)}% of portfolio.`
              : `${diagnosis.position_count || 0} positions across ${(11 - sectorGaps.length)} sectors.`
            }
          />
          <MetricTile
            label="Quality"
            value={swaps.length > 0 ? `${swaps.length} upgrade${swaps.length > 1 ? "s" : ""}` : "No upgrades"}
            status={swapStatus}
            statusLabel={swaps.length > 0 ? "Swaps available" : "Holdings look solid"}
            explanation={swaps.length > 0
              ? `Found higher-conviction alternatives in ${[...new Set(swaps.map((s: any) => s.sector))].join(", ")}.`
              : "All holdings score well relative to sector peers."
            }
          />
          <MetricTile
            label="Risk Exposure"
            value={regimeExposed.length > 0 ? `${regimeExposed.length} regime${regimeExposed.length > 1 ? "s" : ""}` : "Low"}
            status={regimeStatus}
            statusLabel={regimeExposed.length > 0
              ? regimeExposed.map((r: any) => r.regime).join(", ")
              : "No elevated exposure"
            }
            explanation={regimeExposed.length > 0
              ? regimeExposed[0].reason
              : "Your portfolio doesn't have outsized exposure to any single market regime."
            }
            detail={regimeExposed.length > 0 && regimeExposed[0].hedge ? `Hedge: ${regimeExposed[0].hedge}` : undefined}
          />
          <MetricTile
            label="Sector Exposure"
            value={`${11 - sectorGaps.length}/11 sectors`}
            status={sectorGaps.length <= 2 ? "good" : sectorGaps.length <= 4 ? "caution" : "concern"}
            statusLabel={sectorGaps.length === 0 ? "Full coverage" : `Missing ${sectorGaps.length}`}
            explanation={sectorGaps.length > 0
              ? `No exposure to ${sectorGaps.slice(0, 3).join(", ")}${sectorGaps.length > 3 ? ` +${sectorGaps.length - 3} more` : ""}. Sector diversification protects against industry-specific downturns.`
              : "Your portfolio covers all major sectors."
            }
          />
        </div>

        {/* Missing sectors */}
        {sectorGaps.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <p className="metricTileExplain">
              No exposure to: {sectorGaps.join(", ")}
            </p>
          </div>
        )}

        {/* Cautions */}
        {cautions.length > 0 && (
          <div style={{ marginTop: 12 }}>
            {cautions.map((c: string, i: number) => (
              <div key={i} className="cautionCard" style={{ marginBottom: 4 }}>
                <span>⚠ {c}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════
          SECTION 2: ACTIONS
          ══════════════════════════════════════════ */}
      <section ref={actionsRef}>
        {/* Attention Items */}
        {trimTrades.length > 0 && (
          <div style={{ marginBottom: 24 }}>
            <h3 className="strategySectionLabel">NEEDS ATTENTION</h3>
            {trimTrades.map((t: any) => {
              const id = `trim-${t.symbol}`;
              const expanded = expandedItem === id;
              return (
                <div key={id} className="metricTile metricTile--concern" style={{ marginBottom: 8, cursor: "pointer" }} onClick={() => toggle(id)}>
                  <div className="metricTileHeader">
                    <span className="metricTileDot metricTileDot--concern" />
                    <span className="metricTileLabel">{t.symbol} · Concentration</span>
                    <span style={{ marginLeft: "auto", fontSize: "0.78rem", color: "var(--muted)" }}>{expanded ? "▾" : "▸"}</span>
                  </div>
                  <div className="metricTileValue">{t.current_weight_pct?.toFixed(1)}% of portfolio</div>
                  <div className="metricTileStatus">
                    {t.current_weight_pct > 20 ? "Significant single-stock risk" : "Above typical position size"}
                  </div>
                  {expanded && (
                    <div style={{ marginTop: 8 }}>
                      <ExplanationBlock
                        explanation={t.reason || `${t.symbol} is ${t.current_weight_pct?.toFixed(1)}% of your portfolio. If it drops 30%, you lose ${(t.current_weight_pct * 0.3).toFixed(1)}%.`}
                        if_act={`Trim to ${t.target_weight_pct?.toFixed(1)}% — frees $${Number(t.dollar_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })} for diversification.`}
                        if_ignore="You accept the concentration risk at current levels."
                        uncertainty="medium"
                      />
                      <button className="insightActionBtn" style={{ marginTop: 8 }} onClick={(e) => { e.stopPropagation(); onOpenResearch(t.symbol); }}>
                        Research {t.symbol} ▸
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* ── INVESTMENT OPTIONS ─────────────────────────────────── */}
        {(sortedTrades.length > 0 || true) && (
          <div>
            <h3 className="strategySectionLabel">INVESTMENT OPTIONS</h3>
            <p className="strategySectionDesc">
              Three approaches to improve your portfolio. Each has different tradeoffs — pick what works for you.
            </p>

            {/* Option selector pills */}
            <div className="optionPills">
              {[
                { id: "A", label: "Rebalance", desc: "No new money needed" },
                { id: "B", label: "New money", desc: "Deploy fresh capital" },
                { id: "C", label: "Hybrid", desc: "Rebalance + new money" },
              ].map((opt) => (
                <button
                  key={opt.id}
                  className={`optionPill ${activeOption === opt.id ? "optionPillActive" : ""}`}
                  onClick={() => setActiveOption(opt.id)}
                >
                  <span className="optionPillLabel">Option {opt.id}: {opt.label}</span>
                  <span className="optionPillDesc">{opt.desc}</span>
                </button>
              ))}
            </div>

            {/* Option A: Rebalance only */}
            {activeOption === "A" && sortedTrades.length > 0 && (
              <div className="optionCard">
                <div className="optionCardHeader">
                  <div>
                    <h4 className="optionCardTitle">Rebalance existing positions</h4>
                    <p className="optionCardDesc">
                      Trim concentrated positions, redeploy into underweight holdings and gap-filling stocks.
                      {impact.capital_freed > 0 && ` Frees $${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })} from trims.`}
                    </p>
                  </div>
                </div>
                <div className="htGrid">
                  <div className="htRow htRowHeader">
                    <span className="htCell" style={{ flex: 2 }}>Action</span>
                    <span className="htCell" style={{ flex: 2 }}>Symbol</span>
                    <span className="htCell htRight">Current</span>
                    <span className="htCell htRight">Target</span>
                    <span className="htCell htRight">Amount</span>
                  </div>
                  {sortedTrades.map((t: any, i: number) => {
                    const isTrim = t.action === "TRIM";
                    const isBuyNew = t.action === "BUY NEW";
                    return (
                      <div key={`${t.action}-${t.symbol}-${i}`} className="htRow htRowClickable" onClick={() => onSymbolClick(t.swap_to || t.symbol)}>
                        <span className="htCell" style={{ flex: 2 }}>
                          <span className={`tradeBadge tradeBadge${isTrim ? "Trim" : isBuyNew ? "Buy" : t.action === "SWAP" ? "Swap" : "Add"}`}>
                            {t.action === "ADD MORE" ? "ADD" : t.action === "BUY NEW" ? "NEW" : t.action}
                          </span>
                        </span>
                        <span className="htCell htCellSymbol" style={{ flex: 2 }}>
                          {t.symbol}
                          {t.action === "SWAP" && t.swap_to && <span style={{ color: "var(--accent)", fontSize: "0.78rem" }}> → {t.swap_to}</span>}
                        </span>
                        <span className="htCell htRight">{t.current_weight_pct?.toFixed(1) ?? "0.0"}%</span>
                        <span className="htCell htRight">{t.target_weight_pct?.toFixed(1) ?? "—"}%</span>
                        <span className={`htCell htRight ${isTrim ? "negative" : "positive"}`}>
                          {isTrim ? "-" : "+"}${Math.abs(t.dollar_amount || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </span>
                      </div>
                    );
                  })}
                </div>
                <div className="optionProCon">
                  <span className="optionPro">No new capital needed</span>
                  <span className="optionCon">Selling may trigger taxes</span>
                </div>
              </div>
            )}

            {/* Option B: New money */}
            {activeOption === "B" && (
              <div className="optionCard">
                <div className="optionCardHeader">
                  <div>
                    <h4 className="optionCardTitle">Deploy new capital</h4>
                    <p className="optionCardDesc">
                      Keep current positions unchanged. Add fresh money to fill sector gaps and reduce concentration through dilution.
                    </p>
                  </div>
                </div>
                <div className="optionAmountInput">
                  <label className="optionAmountLabel">How much to invest?</label>
                  <div className="optionAmountRow">
                    <span className="optionAmountPrefix">$</span>
                    <input
                      type="number"
                      className="optionAmountField"
                      placeholder="10,000"
                      value={newMoneyAmount}
                      onChange={(e) => {
                        setNewMoneyAmount(e.target.value);
                        const amt = parseFloat(e.target.value);
                        if (amt >= 1000) fetchNewMoney(amt);
                      }}
                    />
                  </div>
                </div>
                {newMoneyLoading && <p className="strategySectionDesc">Calculating allocation...</p>}
                {newMoneyData?.allocations && (
                  <div className="htGrid" style={{ marginTop: 12 }}>
                    <div className="htRow htRowHeader">
                      <span className="htCell" style={{ flex: 3 }}>Investment</span>
                      <span className="htCell htRight">Amount</span>
                      <span className="htCell htRight">%</span>
                    </div>
                    {(newMoneyData.allocations || []).map((a: any, i: number) => (
                      <div key={i} className="htRow">
                        <span className="htCell" style={{ flex: 3 }}>
                          <span className="htCellSymbol">{a.suggested_vehicle || a.category}</span>
                          <span style={{ fontSize: "0.72rem", color: "var(--muted)", display: "block" }}>{a.rationale?.slice(0, 60)}</span>
                        </span>
                        <span className="htCell htRight positive">${a.amount?.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                        <span className="htCell htRight">{a.pct_of_new_money?.toFixed(0)}%</span>
                      </div>
                    ))}
                  </div>
                )}
                {newMoneyData?.summary && (
                  <div className="optionImpact">
                    HHI: {newMoneyData.summary.hhi_before} → {newMoneyData.summary.hhi_after}
                    {newMoneyData.summary.concentration_change && ` · ${newMoneyData.summary.concentration_change}`}
                  </div>
                )}
                {!newMoneyData && !newMoneyLoading && (
                  <p className="strategySectionDesc" style={{ textAlign: "center", padding: 16 }}>
                    Enter an amount above to see your personalized allocation plan.
                  </p>
                )}
                <div className="optionProCon">
                  <span className="optionPro">No selling — no tax impact</span>
                  <span className="optionCon">Requires fresh capital</span>
                </div>
              </div>
            )}

            {/* Option C: Hybrid */}
            {activeOption === "C" && (
              <div className="optionCard">
                <div className="optionCardHeader">
                  <div>
                    <h4 className="optionCardTitle">Rebalance + new money</h4>
                    <p className="optionCardDesc">
                      Partially trim the most concentrated positions AND add new capital. Best of both approaches — maximizes diversification with less extreme selling.
                    </p>
                  </div>
                </div>
                {/* Show half-trims from rebalance */}
                {trimTrades.length > 0 && (
                  <div style={{ marginBottom: 12 }}>
                    <span className="strategySectionLabel" style={{ fontSize: "0.68rem" }}>PARTIAL TRIMS</span>
                    {trimTrades.map((t: any) => {
                      const halfTarget = ((t.current_weight_pct || 0) + (t.target_weight_pct || 0)) / 2;
                      const halfAmount = (t.dollar_amount || 0) / 2;
                      return (
                        <div key={t.symbol} className="htRow htRowClickable" onClick={() => onSymbolClick(t.symbol)}>
                          <span className="htCell htCellSymbol">{t.symbol}</span>
                          <span className="htCell htRight">{t.current_weight_pct?.toFixed(1)}% → {halfTarget.toFixed(1)}%</span>
                          <span className="htCell htRight negative">-${halfAmount.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
                {/* New money input */}
                <div className="optionAmountInput">
                  <label className="optionAmountLabel">Plus new capital:</label>
                  <div className="optionAmountRow">
                    <span className="optionAmountPrefix">$</span>
                    <input
                      type="number"
                      className="optionAmountField"
                      placeholder="50,000"
                      value={newMoneyAmount}
                      onChange={(e) => {
                        setNewMoneyAmount(e.target.value);
                        const amt = parseFloat(e.target.value);
                        if (amt >= 1000) fetchNewMoney(amt);
                      }}
                    />
                  </div>
                </div>
                {newMoneyData?.summary && (
                  <div className="optionImpact">
                    Combined: ${((impact.capital_freed || 0) / 2 + parseFloat(newMoneyAmount || "0")).toLocaleString(undefined, { maximumFractionDigits: 0 })} to deploy
                    {" · "}HHI: {hhi} → ~{Math.max(200, Math.round(hhi * 0.4))}
                  </div>
                )}
                <div className="optionProCon">
                  <span className="optionPro">Best diversification outcome</span>
                  <span className="optionCon">Some selling + new capital needed</span>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════
          SECTION 3: OPPORTUNITIES
          ══════════════════════════════════════════ */}
      <section ref={opportunitiesRef}>
        {/* Quality Swaps */}
        {swaps.length > 0 && (
          <div style={{ marginBottom: 24 }}>
            <h3 className="strategySectionLabel">QUALITY UPGRADES</h3>
            <p className="strategySectionDesc">
              Higher-conviction stocks in the same sector. Not recommendations — alternatives worth exploring.
            </p>
            {swaps.map((s: any, i: number) => (
              <div key={i} className="swapPairRow">
                <div className="swapPairCard swapPairSell" onClick={() => onOpenResearch(s.sell_symbol)}>
                  <span className="swapPairLabel">Current</span>
                  <span className="swapPairSymbol">{s.sell_symbol}</span>
                  <span className="swapPairConv">Conv {Math.round(s.sell_conviction)}</span>
                  <span className="swapPairView">{s.sell_view}</span>
                </div>
                <span className="swapPairArrow">→</span>
                <div className="swapPairCard swapPairBuy" onClick={() => onOpenResearch(s.buy_symbol)}>
                  <span className="swapPairLabel">Alternative</span>
                  <span className="swapPairSymbol">{s.buy_symbol}</span>
                  <span className="swapPairConv">Conv {Math.round(s.buy_conviction)}</span>
                  <span className="swapPairView">{s.buy_view}</span>
                </div>
              </div>
            ))}
          </div>
        )}

      </section>
    </div>
  );
}
