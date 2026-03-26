"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { portfolioStrategy, portfolioXray, newMoneyAllocation } from "@/lib/client";
import { MetricTile } from "@/components/shared/MetricTile";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

const GOALS = [
  { id: "growth", label: "Growth", desc: "Maximize long-term capital appreciation", icon: "📈" },
  { id: "income", label: "Income", desc: "Generate steady cash flow from dividends", icon: "💰" },
  { id: "retirement", label: "Retirement", desc: "Build a nest egg for later years", icon: "🏖️" },
  { id: "preserve", label: "Preserve", desc: "Protect capital, minimize downside", icon: "🛡️" },
];

// Goal-based allocation weights for new money / freed capital
const GOAL_MIX: Record<string, { stocks: number; etfs: number; bonds: number; label: string }> = {
  growth:     { stocks: 0.70, etfs: 0.25, bonds: 0.05, label: "70% stocks, 25% ETFs, 5% bonds" },
  income:     { stocks: 0.30, etfs: 0.30, bonds: 0.40, label: "30% stocks, 30% div ETFs, 40% bonds" },
  retirement: { stocks: 0.50, etfs: 0.35, bonds: 0.15, label: "50% stocks, 35% ETFs, 15% bonds" },
  preserve:   { stocks: 0.20, etfs: 0.40, bonds: 0.40, label: "20% stocks, 40% broad ETFs, 40% bonds" },
};

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail }: Props) {
  const [strategy, setStrategy] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Step state
  const [selectedGoal, setSelectedGoal] = useState<string | null>(() => {
    if (typeof window !== "undefined") return localStorage.getItem("dawo_goal") || null;
    return null;
  });
  const [selectedOption, setSelectedOption] = useState<"A" | "B" | "C" | null>(null);
  const [newMoneyAmount, setNewMoneyAmount] = useState<string>("");
  const [newMoneyData, setNewMoneyData] = useState<any>(null);
  const [newMoneyLoading, setNewMoneyLoading] = useState(false);
  const [completedTrades, setCompletedTrades] = useState<Set<string>>(() => {
    if (typeof window !== "undefined") {
      try { return new Set(JSON.parse(localStorage.getItem("dawo_completed_trades") || "[]")); }
      catch { return new Set(); }
    }
    return new Set();
  });
  const [expandedTrim, setExpandedTrim] = useState<string | null>(null);

  const step1Ref = useRef<HTMLElement>(null);
  const step2Ref = useRef<HTMLElement>(null);
  const step3Ref = useRef<HTMLElement>(null);
  const step4Ref = useRef<HTMLElement>(null);

  const scrollToStep = (n: number) => {
    const refs = [step1Ref, step2Ref, step3Ref, step4Ref];
    const ref = refs[n - 1];
    if (ref?.current) {
      const scrollParent = ref.current.closest(".contentZone") as HTMLElement | null;
      if (scrollParent) {
        const elRect = ref.current.getBoundingClientRect();
        const parentRect = scrollParent.getBoundingClientRect();
        scrollParent.scrollTo({
          top: scrollParent.scrollTop + (elRect.top - parentRect.top) - 20,
          behavior: "smooth",
        });
      } else {
        ref.current.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
  };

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

  const selectGoal = (goalId: string) => {
    setSelectedGoal(goalId);
    if (typeof window !== "undefined") localStorage.setItem("dawo_goal", goalId);
    setTimeout(() => step2Ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 100);
  };

  const toggleTrade = (tradeKey: string) => {
    setCompletedTrades(prev => {
      const next = new Set(prev);
      if (next.has(tradeKey)) next.delete(tradeKey);
      else next.add(tradeKey);
      if (typeof window !== "undefined") localStorage.setItem("dawo_completed_trades", JSON.stringify([...next]));
      return next;
    });
  };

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
  const tradeSequence: string[] = strategy.trade_sequence || [];

  // Transparency data (NEW — surfaces hidden intelligence)
  const correlationClusters: any[] = strategy.correlation_clusters || [];
  const factorSummary = strategy.factor_summary || {};

  const trimTrades = allTrades.filter((t: any) => t.action === "TRIM");
  const addTrades = allTrades.filter((t: any) => t.action === "ADD MORE" || t.action === "BUY NEW");
  const swapTrades = allTrades.filter((t: any) => t.action === "SWAP");

  const hhi = diagnosis.concentration?.hhi || 0;
  const sectorGaps = diagnosis.sector_gaps || [];
  const regimeExposed = regime.filter((r: any) => r.exposure !== "low");
  const totalValue = diagnosis.portfolio_value || 0;
  const posCount = diagnosis.position_count || 0;

  // Key insight
  const topTrim = trimTrades[0];
  const keyInsight = topTrim
    ? `Your biggest risk is concentration — ${topTrim.symbol} is ${topTrim.current_weight_pct?.toFixed(0)}% of your portfolio. If it drops 30%, you lose ${(topTrim.current_weight_pct * 0.3).toFixed(0)}%.`
    : sectorGaps.length > 3
      ? `You're missing ${sectorGaps.length} sectors, leaving your portfolio vulnerable to industry-specific downturns.`
      : "Your portfolio is reasonably balanced. Minor optimizations available.";

  // Step completion
  const currentStep = !selectedGoal ? 1 : !selectedOption ? 3 : 4;

  // MetricTile helpers
  const hhiStatus = hhi < 1000 ? "good" as const : hhi < 2000 ? "caution" as const : "concern" as const;
  const swapStatus = swaps.length === 0 ? "good" as const : "caution" as const;
  const regimeStatus = regimeExposed.length === 0 ? "good" as const : regimeExposed.some((r: any) => r.exposure === "high") ? "concern" as const : "caution" as const;
  const sectorStatus = sectorGaps.length <= 2 ? "good" as const : sectorGaps.length <= 4 ? "caution" as const : "concern" as const;

  // Action plan trades based on selected option
  const actionTrades = selectedOption === "A" ? [...trimTrades, ...addTrades, ...swapTrades]
    : selectedOption === "B" ? [] // new money only, no existing trades
    : selectedOption === "C" ? trimTrades // hybrid: partial trims only
    : [];

  const goalMix = GOAL_MIX[selectedGoal || "growth"];

  return (
    <div className="advisorSession">
      {/* ── Step Indicator ────────────────────────────────────── */}
      <div className="stepIndicator">
        {[
          { n: 1, label: "Goal" },
          { n: 2, label: "Diagnosis" },
          { n: 3, label: "Options" },
          { n: 4, label: "Action Plan" },
        ].map((s, i) => (
          <div key={s.n} className={`stepDot ${currentStep >= s.n ? "stepDotActive" : ""} ${currentStep === s.n ? "stepDotCurrent" : ""}`} onClick={() => scrollToStep(s.n)} style={{ cursor: "pointer" }}>
            <span className="stepDotNum">{s.n}</span>
            <span className="stepDotLabel">{s.label}</span>
            {i < 3 && <span className="stepDotLine" />}
          </div>
        ))}
      </div>

      {/* ══════════════════════════════════════════════════════
          STEP 1: YOUR GOAL
          ══════════════════════════════════════════════════════ */}
      <section className="advisorStep" ref={step1Ref}>
        <h2 className="advisorNarrative">What are you investing for?</h2>
        <p className="advisorSubtext">This shapes all recommendations below.</p>

        <div className="goalPickerGrid">
          {GOALS.map((g) => (
            <button
              key={g.id}
              className={`goalCard ${selectedGoal === g.id ? "goalCardSelected" : ""}`}
              onClick={() => selectGoal(g.id)}
            >
              <span className="goalCardIcon">{g.icon}</span>
              <span className="goalCardLabel">{g.label}</span>
              <span className="goalCardDesc">{g.desc}</span>
            </button>
          ))}
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════
          STEP 2: YOUR PORTFOLIO TODAY
          ══════════════════════════════════════════════════════ */}
      {selectedGoal && (
        <section className="advisorStep" ref={step2Ref}>
          <h2 className="advisorNarrative">Here&apos;s what Dawo sees in your portfolio.</h2>

          {/* Key insight callout */}
          <div className="keyInsight">
            <p>{keyInsight}</p>
          </div>

          {/* 2x2 MetricTile grid */}
          <div className="healthGrid">
            <MetricTile
              label="Concentration"
              value={`HHI: ${hhi.toLocaleString()}`}
              status={hhiStatus}
              statusLabel={hhi > 2500 ? "Very concentrated" : hhi > 1500 ? "Concentrated" : hhi > 1000 ? "Moderate" : "Diversified"}
              benchmark="S&P 500: ~50"
              explanation={topTrim ? `${topTrim.symbol} at ${topTrim.current_weight_pct?.toFixed(1)}%. ${posCount} positions.` : `${posCount} positions.`}
            />
            <MetricTile
              label="Quality"
              value={swaps.length > 0 ? `${swaps.length} upgrade${swaps.length > 1 ? "s" : ""}` : "Solid"}
              status={swapStatus}
              statusLabel={swaps.length > 0 ? "Swaps available" : "Holdings look good"}
              explanation={swaps.length > 0 ? `Better alternatives in ${[...new Set(swaps.map((s: any) => s.sector))].join(", ")}.` : "All holdings score well vs peers."}
            />
            <MetricTile
              label="Risk"
              value={regimeExposed.length > 0 ? `${regimeExposed.length} regime${regimeExposed.length > 1 ? "s" : ""}` : "Low"}
              status={regimeStatus}
              statusLabel={regimeExposed.length > 0 ? regimeExposed[0].regime : "No elevated exposure"}
              explanation={regimeExposed.length > 0 ? regimeExposed[0].reason : "No outsized regime exposure."}
            />
            <MetricTile
              label="Sectors"
              value={`${11 - sectorGaps.length}/11`}
              status={sectorStatus}
              statusLabel={sectorGaps.length === 0 ? "Full coverage" : `Missing ${sectorGaps.length}`}
              explanation={sectorGaps.length > 0 ? `No: ${sectorGaps.slice(0, 3).join(", ")}${sectorGaps.length > 3 ? ` +${sectorGaps.length - 3}` : ""}.` : "All sectors covered."}
            />
          </div>

          {/* ── Regime Vulnerability ─────────────────────────── */}
          {regimeExposed.length > 0 && (
            <div className="insightBlock">
              <h3 className="insightBlockTitle">What could go wrong</h3>
              {regimeExposed.map((r: any, i: number) => (
                <div key={i} className={`regimeCard regimeExposure${r.exposure === "high" ? "High" : "Mod"}`}>
                  <div className="regimeCardHeader">
                    <span className="regimeCardName">{r.regime === "recession" ? "📉 Recession" : r.regime === "rate_spike" ? "📊 Rate Spike" : r.regime === "credit_stress" ? "💳 Credit Stress" : r.regime}</span>
                    <span className={`regimeBadge regimeBadge${r.exposure}`}>{r.exposure}</span>
                  </div>
                  <p className="regimeCardReason">{r.reason}</p>
                  {r.hedge && <p className="regimeCardHedge">💡 {r.hedge}</p>}
                </div>
              ))}
            </div>
          )}

          {/* ── Correlation Insight ──────────────────────────── */}
          {correlationClusters.length > 0 && (
            <div className="insightBlock">
              <h3 className="insightBlockTitle">Hidden correlation risk</h3>
              {correlationClusters.slice(0, 2).map((cl: any, i: number) => (
                <div key={i} className="correlationCard">
                  <div className="correlationSymbols">
                    {cl.symbols.map((s: string) => (
                      <span key={s} className="correlationChip" onClick={() => onOpenResearch(s)}>{s}</span>
                    ))}
                  </div>
                  <p className="correlationNote">{cl.note}</p>
                </div>
              ))}
              <p className="insightBlockFooter">
                Your {posCount} positions may have fewer independent bets than you think.
              </p>
            </div>
          )}

          {/* ── Factor Profile ───────────────────────────────── */}
          {factorSummary.beta && (
            <div className="insightBlock">
              <h3 className="insightBlockTitle">Your portfolio style</h3>
              <div className="factorBars">
                {[
                  { label: "Beta", value: factorSummary.beta, baseline: 1.0, format: (v: number) => `${v.toFixed(1)}×` },
                  { label: "Growth", value: factorSummary.growth, baseline: 0, format: (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}` },
                  { label: "Value", value: factorSummary.value, baseline: 0, format: (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}` },
                  { label: "Momentum", value: factorSummary.momentum, baseline: 0, format: (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}` },
                  { label: "Quality", value: factorSummary.quality, baseline: 0, format: (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}` },
                ].map((f) => {
                  const normalized = f.label === "Beta"
                    ? Math.min((f.value - 0.5) / 2, 1) // 0.5-2.5 → 0-1
                    : (f.value + 1) / 2; // -1 to +1 → 0 to 1
                  const barPct = Math.max(5, Math.min(95, normalized * 100));
                  const isOverweight = f.label === "Beta" ? f.value > 1.2 : f.value > 0.15;
                  const isUnderweight = f.label === "Beta" ? f.value < 0.8 : f.value < -0.15;
                  return (
                    <div key={f.label} className="factorBarRow">
                      <span className="factorBarLabel">{f.label}</span>
                      <div className="factorBarTrack">
                        <div className="factorBarCenter" />
                        <div
                          className={`factorBarFill ${isOverweight ? "factorBarHigh" : isUnderweight ? "factorBarLow" : "factorBarNeutral"}`}
                          style={{ left: `${Math.min(barPct, 50)}%`, width: `${Math.abs(barPct - 50)}%` }}
                        />
                      </div>
                      <span className={`factorBarValue ${isOverweight ? "factorBarValueHigh" : isUnderweight ? "factorBarValueLow" : ""}`}>
                        {f.format(f.value)}
                      </span>
                    </div>
                  );
                })}
              </div>
              <p className="insightBlockFooter">{factorSummary.headline}</p>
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
      )}

      {/* ══════════════════════════════════════════════════════
          STEP 3: YOUR OPTIONS
          ══════════════════════════════════════════════════════ */}
      {selectedGoal && (
        <section className="advisorStep" ref={step3Ref}>
          <h2 className="advisorNarrative">Here are your options.</h2>
          <p className="advisorSubtext">Three approaches, each with different tradeoffs. Pick the one that fits.</p>

          {/* Option A: Rebalance */}
          <div
            className={`optionBlock ${selectedOption === "A" ? "optionBlockSelected" : ""}`}
            onClick={() => { setSelectedOption("A"); setTimeout(() => step4Ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 100); }}
          >
            <div className="optionBlockHeader">
              <div className="optionBlockBadge">A</div>
              <div>
                <h3 className="optionBlockTitle">Rebalance existing positions</h3>
                <p className="optionBlockDesc">
                  Trim concentrated positions, redeploy into underweight holdings and gap-filling stocks.
                  {impact.capital_freed > 0 && ` Frees $${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })}.`}
                </p>
              </div>
            </div>
            {/* Impact preview — always visible */}
            <div className="optionImpactPreview">
              {hhi > 0 && <span>HHI: {hhi.toLocaleString()} → ~{impact.estimated_hhi_after || "—"}</span>}
              {factorSummary.beta && <span>Beta: {factorSummary.beta}× → ~1.1×</span>}
              {sectorGaps.length > 0 && <span>Missing: {sectorGaps.length} → {impact.gaps_remaining || "—"}</span>}
              {impact.capital_freed > 0 && <span>Freed: ${impact.capital_freed.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>}
            </div>
            {selectedOption === "A" && (
              <div className="optionBlockBody">
                <p className="optionBlockMix">Allocation: {goalMix.label}</p>
                <div className="optionProCon">
                  <span className="optionPro">✓ No new capital needed</span>
                  <span className="optionCon">✗ Selling may trigger taxes</span>
                </div>
              </div>
            )}
          </div>

          {/* Option B: New Money */}
          <div
            className={`optionBlock ${selectedOption === "B" ? "optionBlockSelected" : ""}`}
            onClick={() => { setSelectedOption("B"); setTimeout(() => step4Ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 100); }}
          >
            <div className="optionBlockHeader">
              <div className="optionBlockBadge">B</div>
              <div>
                <h3 className="optionBlockTitle">Deploy new capital</h3>
                <p className="optionBlockDesc">Keep current positions, add fresh money to fill gaps and dilute concentration.</p>
              </div>
            </div>
            {selectedOption === "B" && (
              <div className="optionBlockBody">
                <div className="optionAmountInput">
                  <label className="optionAmountLabel">How much?</label>
                  <div className="optionAmountRow">
                    <span className="optionAmountPrefix">$</span>
                    <input
                      type="number"
                      className="optionAmountField"
                      placeholder="10,000"
                      value={newMoneyAmount}
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => {
                        setNewMoneyAmount(e.target.value);
                        const amt = parseFloat(e.target.value);
                        if (amt >= 1000) fetchNewMoney(amt);
                      }}
                    />
                  </div>
                  <div className="quickAmounts">
                    {[10000, 25000, 50000, 100000].map((a) => (
                      <button key={a} className="quickAmountBtn" onClick={(e) => { e.stopPropagation(); setNewMoneyAmount(String(a)); fetchNewMoney(a); }}>
                        ${(a / 1000).toFixed(0)}K
                      </button>
                    ))}
                  </div>
                </div>
                <p className="optionBlockMix">Allocation: {goalMix.label}</p>
                <div className="optionProCon">
                  <span className="optionPro">No selling — no tax impact</span>
                  <span className="optionCon">Requires fresh capital</span>
                </div>
              </div>
            )}
          </div>

          {/* Option C: Hybrid */}
          <div
            className={`optionBlock ${selectedOption === "C" ? "optionBlockSelected" : ""}`}
            onClick={() => { setSelectedOption("C"); setTimeout(() => step4Ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 100); }}
          >
            <div className="optionBlockHeader">
              <div className="optionBlockBadge optionBlockBadgeRecommended">C</div>
              <div>
                <h3 className="optionBlockTitle">Hybrid <span className="optionRecommended">Recommended</span></h3>
                <p className="optionBlockDesc">Partially trim the most concentrated positions AND add new capital. Best diversification outcome.</p>
              </div>
            </div>
            {selectedOption === "C" && (
              <div className="optionBlockBody">
                <div className="optionAmountInput">
                  <label className="optionAmountLabel">New capital to add:</label>
                  <div className="optionAmountRow">
                    <span className="optionAmountPrefix">$</span>
                    <input
                      type="number"
                      className="optionAmountField"
                      placeholder="50,000"
                      value={newMoneyAmount}
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => {
                        setNewMoneyAmount(e.target.value);
                        const amt = parseFloat(e.target.value);
                        if (amt >= 1000) fetchNewMoney(amt);
                      }}
                    />
                  </div>
                </div>
                <p className="optionBlockMix">Allocation: {goalMix.label}</p>
                <div className="optionProCon">
                  <span className="optionPro">Best overall diversification</span>
                  <span className="optionCon">Some selling + new capital</span>
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════════════════
          STEP 4: YOUR ACTION PLAN
          ══════════════════════════════════════════════════════ */}
      {selectedOption && (
        <section className="advisorStep" ref={step4Ref}>
          <h2 className="advisorNarrative">
            Your action plan{selectedOption === "A" ? " (Rebalance)" : selectedOption === "B" ? " (New Money)" : " (Hybrid)"}.
          </h2>
          <p className="advisorSubtext">Execute these in order. Check off as you complete them.</p>

          {/* Option A: Full rebalance trades */}
          {selectedOption === "A" && (
            <div className="actionList">
              {[...trimTrades, ...addTrades, ...swapTrades].map((t: any, i: number) => {
                const key = `${t.action}-${t.symbol}`;
                const done = completedTrades.has(key);
                const isTrim = t.action === "TRIM";
                const isBuyNew = t.action === "BUY NEW";
                return (
                  <div key={key} className={`actionItem ${done ? "actionItemDone" : ""}`}>
                    <button className="actionCheckbox" onClick={() => toggleTrade(key)}>
                      {done ? "✓" : i + 1}
                    </button>
                    <div className="actionContent" onClick={() => onSymbolClick(t.swap_to || t.symbol)}>
                      <span className={`tradeBadge tradeBadge${isTrim ? "Trim" : isBuyNew ? "Buy" : t.action === "SWAP" ? "Swap" : "Add"}`}>
                        {t.action === "ADD MORE" ? "ADD" : t.action === "BUY NEW" ? "NEW" : t.action}
                      </span>
                      <span className="actionSymbol">{t.symbol}</span>
                      {t.action === "SWAP" && t.swap_to && <span style={{ color: "var(--accent)" }}> → {t.swap_to}</span>}
                      <span className={`actionAmount ${isTrim ? "negative" : "positive"}`}>
                        {isTrim ? "-" : "+"}${Math.abs(t.dollar_amount || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                    </div>
                    {t.reasoning?.rationale && <p className="actionRationale">{t.reasoning.rationale}</p>}
                    {!t.reasoning?.rationale && t.reason && <p className="actionRationale">{t.reason}</p>}
                    {t.reasoning && (
                      <div className="actionReasoningChips">
                        {t.reasoning.conviction && <span className="reasoningChip">Conv: {t.reasoning.conviction}/100</span>}
                        {t.reasoning.volatility_pct > 0 && <span className="reasoningChip">Vol: {t.reasoning.volatility_pct}%</span>}
                        {t.reasoning.correlation_cluster && <span className="reasoningChip reasoningChipWarn">Correlated cluster</span>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* Option B: New money allocation */}
          {selectedOption === "B" && (
            <div>
              {newMoneyLoading && <p className="advisorSubtext">Calculating allocation...</p>}
              {newMoneyData?.allocations ? (
                <div className="actionList">
                  {(newMoneyData.allocations || []).map((a: any, i: number) => {
                    const key = `buy-${a.suggested_vehicle || a.category}`;
                    const done = completedTrades.has(key);
                    return (
                      <div key={key} className={`actionItem ${done ? "actionItemDone" : ""}`}>
                        <button className="actionCheckbox" onClick={() => toggleTrade(key)}>
                          {done ? "✓" : i + 1}
                        </button>
                        <div className="actionContent">
                          <span className="tradeBadge tradeBadgeBuy">BUY</span>
                          <span className="actionSymbol">{a.suggested_vehicle || a.category}</span>
                          <span className="actionAmount positive">
                            +${a.amount?.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                          </span>
                        </div>
                        {a.rationale && <p className="actionRationale">{a.rationale}</p>}
                      </div>
                    );
                  })}
                </div>
              ) : !newMoneyLoading && (
                <p className="advisorSubtext" style={{ textAlign: "center", padding: 24 }}>
                  Enter an amount in Step 3 to see your personalized allocation.
                </p>
              )}
              {newMoneyData?.summary && (
                <div className="optionImpact">
                  Concentration: {newMoneyData.summary.hhi_before} → {newMoneyData.summary.hhi_after} HHI
                  {newMoneyData.summary.concentration_change && ` · ${newMoneyData.summary.concentration_change}`}
                </div>
              )}
            </div>
          )}

          {/* Option C: Hybrid — partial trims + new money */}
          {selectedOption === "C" && (
            <div>
              <h4 className="actionGroupLabel">Trim these positions</h4>
              <div className="actionList">
                {trimTrades.map((t: any, i: number) => {
                  const key = `trim-${t.symbol}`;
                  const done = completedTrades.has(key);
                  const halfAmount = (t.dollar_amount || 0) / 2;
                  return (
                    <div key={key} className={`actionItem ${done ? "actionItemDone" : ""}`}>
                      <button className="actionCheckbox" onClick={() => toggleTrade(key)}>
                        {done ? "✓" : i + 1}
                      </button>
                      <div className="actionContent" onClick={() => onSymbolClick(t.symbol)}>
                        <span className="tradeBadge tradeBadgeTrim">TRIM</span>
                        <span className="actionSymbol">{t.symbol}</span>
                        <span className="actionAmount negative">
                          -${halfAmount.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>

              {newMoneyData?.allocations && (
                <>
                  <h4 className="actionGroupLabel" style={{ marginTop: 16 }}>Deploy capital into</h4>
                  <div className="actionList">
                    {(newMoneyData.allocations || []).map((a: any, i: number) => {
                      const key = `buy-${a.suggested_vehicle || a.category}`;
                      const done = completedTrades.has(key);
                      return (
                        <div key={key} className={`actionItem ${done ? "actionItemDone" : ""}`}>
                          <button className="actionCheckbox" onClick={() => toggleTrade(key)}>
                            {done ? "✓" : trimTrades.length + i + 1}
                          </button>
                          <div className="actionContent">
                            <span className="tradeBadge tradeBadgeBuy">BUY</span>
                            <span className="actionSymbol">{a.suggested_vehicle || a.category}</span>
                            <span className="actionAmount positive">+${a.amount?.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </div>
          )}

          {/* Completion message */}
          {completedTrades.size > 0 && completedTrades.size >= actionTrades.length && actionTrades.length > 0 && (
            <div className="strategyComplete">
              <span>✓</span> All actions completed. Dawo will re-analyze your portfolio.
            </div>
          )}
        </section>
      )}
    </div>
  );
}
