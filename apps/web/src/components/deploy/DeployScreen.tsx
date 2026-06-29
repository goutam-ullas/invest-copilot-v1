"use client";

/**
 * DeployScreen — Macro Research Desk, Track B: the dedicated "I have $X — what
 * do I do now?" surface. The top-down activation flow for the "I just freed up
 * capital / got a bonus — where do I deploy?" moment, ending in a CAPTURED
 * allocation conviction (feeds ACC).
 *
 * Redesigned (2026-06-27) to LEAD WITH THE USER'S QUESTION. One scroll, top to
 * bottom:
 *   1. The ask          — slim DeployBuilder: "I have $___ to put to work".
 *                         Amount-led; sectors optional. A goal-seed selector +
 *                         a goal can prefill the ask.
 *   2. Dawo's read      — on Build, a condensed grounding line (regime +
 *                         portfolio-fit), with the FULL MacroViewRead collapsed
 *                         behind a "Why this direction" expander.
 *   3. The plan         — ResearchPlanCard (work shown): allocation, phasing,
 *                         fit, steps.
 *   4. Refine           — re-open the builder pre-filled with the last params →
 *                         Re-run in place (+ quick tweak chips).
 *   5. AllocationCapture — "what's your call?" → one because → N convictions.
 *
 * useRedesign()-gated by the caller (AppLayout mounts this only for the deploy
 * surface). Research-not-advice throughout: Dawo supplies the macro case + the
 * names; the user authors the call. Robust to missing data (graceful empty /
 * loading / Pro-gate states) — every section degrades cleanly.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchGoals, getMacroView, runResearchPlan } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { InvestmentGoal, MacroView } from "@/lib/types";
import { ResearchPlanCard, type ResearchPlanResult } from "@/components/chat/ResearchPlanCard";
import { MacroViewRead, exposureSectorName } from "./MacroViewRead";
import {
  DeployBuilder,
  type DeployBuilderSeed,
  type DeployBuilderState,
  type DeployObjective,
} from "./DeployBuilder";
import { AllocationCapture, type AllocationCaptureItem } from "./AllocationCapture";
import { DeployVerificationPanel } from "./DeployVerificationPanel";

const REGION = "us";

const SUB = "0.66rem";

function ScreenHeader() {
  return (
    <header style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <h1
        className="rd-display"
        style={{ margin: 0, fontSize: "1.55rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
      >
        Deploy new capital
      </h1>
      <p style={{ margin: 0, fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.55, maxWidth: 620 }}>
        Got cash to put to work? Start from your question — name the amount — and Dawo proposes the
        direction from the regime, builds a plan, and lets you author the call.
      </p>
    </header>
  );
}

function SecHead({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="rd-sechead"
      style={{ fontSize: SUB, fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}
    >
      {children}
    </div>
  );
}

function SkeletonBlock({ height = 180 }: { height?: number }) {
  return (
    <div
      aria-hidden
      style={{
        height,
        borderRadius: 14,
        background: "var(--card2)",
        border: "1px solid var(--border-soft, var(--border))",
        opacity: 0.6,
      }}
    />
  );
}

/** Map an investment-goal `goal_type` onto a deploy objective. */
function goalTypeToObjective(goalType: string | null | undefined): DeployObjective {
  switch ((goalType || "").toLowerCase()) {
    case "growth":
      return "growth";
    case "income":
      return "quality"; // income → durable, lower-beta quality names
    case "preservation":
      return "value"; // preserve → cheaper, defensive multiples
    case "balanced":
    case "retirement":
    default:
      return "balanced";
  }
}

/** A higher position cap for aggressive risk, tighter for conservative —
 *  nudges top_n (more names = more diversified for conservative). */
function riskToTopN(risk: string | null | undefined): number {
  switch ((risk || "").toLowerCase()) {
    case "aggressive":
      return 5; // fewer, higher-conviction names
    case "conservative":
      return 8; // more names, more spread
    case "moderate":
    default:
      return 6;
  }
}

/** Goal-seed selector — "Deploy toward: [a saved goal] ▾". Hidden when the user
 *  has no goals. On select, the parent prefills the ask from the goal. */
function GoalSeedSelector({
  goals,
  selectedId,
  onSelect,
}: {
  goals: InvestmentGoal[];
  selectedId: number | null;
  onSelect: (goal: InvestmentGoal | null) => void;
}) {
  if (!goals || goals.length === 0) return null;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
      <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text-2)" }}>Deploy toward</span>
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          background: "var(--input-bg, var(--card2))",
          border: "1px solid var(--border)",
          borderRadius: 10,
          padding: "0 4px 0 10px",
        }}
      >
        <select
          value={selectedId == null ? "" : String(selectedId)}
          onChange={(e) => {
            const v = e.target.value;
            if (!v) { onSelect(null); return; }
            const g = goals.find((x) => String(x.id) === v) || null;
            onSelect(g);
          }}
          aria-label="Deploy toward a saved goal"
          style={{
            background: "transparent",
            border: "none",
            outline: "none",
            color: "var(--text)",
            fontFamily: "inherit",
            fontSize: "0.84rem",
            fontWeight: 600,
            padding: "8px 6px",
            cursor: "pointer",
          }}
        >
          <option value="">No specific goal</option>
          {goals.map((g) => (
            <option key={g.id} value={String(g.id)}>
              {g.name || g.goal_type || `Goal ${g.id}`}
            </option>
          ))}
        </select>
      </div>
      {selectedId != null && (
        <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          prefilled the amount + objective from your goal
        </span>
      )}
    </div>
  );
}

export function DeployScreen({ initialAmount }: { initialAmount?: number }) {
  const [view, setView] = useState<MacroView | null>(null);
  const [viewLoading, setViewLoading] = useState(true);
  const [viewError, setViewError] = useState(false);

  const [goals, setGoals] = useState<InvestmentGoal[]>([]);
  const [selectedGoalId, setSelectedGoalId] = useState<number | null>(null);

  const [plan, setPlan] = useState<ResearchPlanResult | null>(null);
  const [planBusy, setPlanBusy] = useState(false);

  // The last params used to build the plan — drives the refine re-open.
  const [lastParams, setLastParams] = useState<DeployBuilderState | null>(null);
  // The top_n used on the last run — "More names" bumps it on re-run.
  const lastTopNRef = useRef(6);
  // Controlled prefill for the builder (goal-seed / initial amount / refine).
  const [seed, setSeed] = useState<DeployBuilderSeed | undefined>(
    initialAmount != null && initialAmount > 0 ? { amountUsd: initialAmount, seedKey: 1 } : undefined,
  );
  const seedKeyRef = useRef(initialAmount != null && initialAmount > 0 ? 1 : 0);
  // Whether the refine builder is open (after a plan renders).
  const [refineOpen, setRefineOpen] = useState(false);

  const askRef = useRef<HTMLDivElement | null>(null);
  const planRef = useRef<HTMLDivElement | null>(null);
  const refineRef = useRef<HTMLDivElement | null>(null);
  const [whyOpen, setWhyOpen] = useState(false);

  // Load the house macro view (soft404 → null → graceful "updating" state).
  useEffect(() => {
    let alive = true;
    (async () => {
      setViewLoading(true);
      setViewError(false);
      try {
        const v = await getMacroView(REGION);
        if (!alive) return;
        setView(v);
      } catch {
        if (!alive) return;
        setViewError(true);
      } finally {
        if (alive) setViewLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Load the user's investment goals (for goal-seeding). Graceful on failure /
  // empty — the selector simply doesn't render.
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetchGoals();
        if (!alive) return;
        setGoals(res?.goals || []);
      } catch {
        if (alive) setGoals([]);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    trackEvent("deploy_surface_opened", { has_macro_view: !!view, has_initial_amount: !!initialAmount });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // When the chat-trigger initial amount arrives (or changes), seed the ask +
  // scroll to it. Don't clobber the no-amount path.
  useEffect(() => {
    if (initialAmount != null && initialAmount > 0) {
      seedKeyRef.current += 1;
      setSeed({ amountUsd: initialAmount, seedKey: seedKeyRef.current });
      requestAnimationFrame(() => askRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    }
  }, [initialAmount]);

  const scrollTo = (ref: React.RefObject<HTMLDivElement | null>) => {
    requestAnimationFrame(() => ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
  };

  // Resolve the sectors to screen: the user's picks, else the macro lean_into so
  // Dawo proposes the direction (sectors are no longer a gate).
  const macroLeanSectors = useMemo(() => {
    const raw = view?.favored_exposures?.lean_into || [];
    const out: string[] = [];
    const seen = new Set<string>();
    for (const r of raw) {
      const name = exposureSectorName(r);
      const key = name.toLowerCase();
      if (name && !seen.has(key)) {
        seen.add(key);
        out.push(name);
      }
    }
    return out;
  }, [view]);

  const runPlan = useCallback(
    async (state: DeployBuilderState, topNOverride?: number) => {
      // Sectors: the user's picks if any, else the macro lean_into (Dawo proposes).
      const sectors = state.sectors.filter(Boolean);
      const effectiveSectors = sectors.length > 0 ? sectors : macroLeanSectors;
      setLastParams(state);
      setPlanBusy(true);
      setPlan(null);
      setRefineOpen(false);
      // Build the screen_query from the objective + (effective) sectors.
      const obj = state.objective === "balanced" ? "balanced quality" : `${state.objective}`;
      const where = effectiveSectors.length > 0 ? ` in ${effectiveSectors.join(", ")}` : "";
      const screen_query = `high quality ${obj} names${where}`;
      // top_n: an explicit override (the "More names" tweak) wins; otherwise the
      // goal's risk band (if a goal is selected), else the default 6. Clamp 4–12.
      const baseTopN = selectedGoalId != null ? riskToTopN(goalRiskFor(goals, selectedGoalId)) : 6;
      const topN = Math.max(4, Math.min(12, topNOverride ?? baseTopN));
      lastTopNRef.current = topN;
      trackEvent("deploy_plan_requested", {
        sector_count: effectiveSectors.length,
        used_macro_default: sectors.length === 0,
        objective: state.objective,
        phased: state.phased,
        mode: state.mode,
        amount_usd: state.amountUsd || 0,
        top_n: topN,
      });
      try {
        const res = await runResearchPlan({
          screen_query,
          amount_usd: state.amountUsd ?? undefined,
          objective: state.objective,
          phased: state.phased,
          top_n: topN,
        });
        setPlan(res);
        scrollTo(planRef);
      } finally {
        setPlanBusy(false);
      }
    },
    [macroLeanSectors, selectedGoalId, goals],
  );

  // ── Goal-seed → prefill the ask ──
  const handleSelectGoal = useCallback((goal: InvestmentGoal | null) => {
    if (!goal) {
      setSelectedGoalId(null);
      return;
    }
    setSelectedGoalId(goal.id);
    seedKeyRef.current += 1;
    setSeed({
      amountUsd: goal.target_amount > 0 ? goal.target_amount : null,
      objective: goalTypeToObjective(goal.goal_type),
      seedKey: seedKeyRef.current,
    });
    trackEvent("deploy_goal_seeded", { goal_type: goal.goal_type, target_amount: goal.target_amount || 0 });
  }, []);

  // ── Refine controls ──
  const openRefine = useCallback(() => {
    setRefineOpen(true);
    requestAnimationFrame(() => refineRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }, []);

  // Quick tweak chips: adjust the last params + re-run without re-opening the form.
  const tweakMoreNames = useCallback(() => {
    if (!lastParams) return;
    trackEvent("deploy_refine_tweak", { tweak: "more_names" });
    // "More names" = re-run with the same params but a bumped top_n.
    runPlan(lastParams, lastTopNRef.current + 2);
  }, [lastParams, runPlan]);

  const tweakObjective = useCallback(
    (objective: DeployObjective) => {
      if (!lastParams) return;
      trackEvent("deploy_refine_tweak", { tweak: "objective", objective });
      runPlan({ ...lastParams, objective });
    },
    [lastParams, runPlan],
  );

  // The capture items come from the plan's allocation (symbol + plan weight).
  const captureItems: AllocationCaptureItem[] = (plan?.allocation || [])
    .map((a) => ({ symbol: a.symbol, pct: Number(a.pct_of_plan) || 0 }))
    .filter((it) => it.symbol);

  const planIsBuildable = !!plan && plan.ok !== false && !plan.gated && captureItems.length > 0;

  // The condensed grounding line (regime + portfolio-fit), shown once a plan exists.
  const groundingLine = useMemo(() => buildGroundingLine(view, plan), [view, plan]);

  return (
    <div style={{ padding: "20px 22px 64px", maxWidth: 820, width: "100%", minWidth: 0, boxSizing: "border-box", margin: "0 auto", display: "flex", flexDirection: "column", gap: 22 }}>
      <ScreenHeader />

      {/* Goal-seed selector — hidden when the user has no goals. */}
      <GoalSeedSelector goals={goals} selectedId={selectedGoalId} onSelect={handleSelectGoal} />

      {/* 1 — The ask (leads). */}
      <div ref={askRef}>
        <DeployBuilder view={view} busy={planBusy} onBuild={runPlan} seed={seed} />
      </div>

      {/* 2 — Dawo's read (grounding answer, not the opener). Shown once a plan
          is requested; the FULL macro view is collapsed behind the expander. */}
      {(planBusy || plan) && (
        <section
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 12,
            padding: "16px 18px",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 14,
          }}
        >
          <SecHead>Dawo&apos;s read — the direction</SecHead>
          <p style={{ margin: 0, fontSize: "0.92rem", lineHeight: 1.6, color: "var(--text)" }}>
            {groundingLine}
          </p>
          {viewLoading ? (
            <SkeletonBlock height={40} />
          ) : view ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <button
                type="button"
                onClick={() => setWhyOpen((o) => !o)}
                aria-expanded={whyOpen}
                style={{
                  alignSelf: "flex-start",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  background: "transparent",
                  border: "none",
                  padding: "2px 0",
                  fontSize: "0.82rem",
                  fontWeight: 600,
                  color: "var(--accent-text, var(--accent))",
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                Why this direction — Dawo&apos;s regime read {whyOpen ? "▴" : "▾"}
              </button>
              {whyOpen && <MacroViewRead view={view} />}
            </div>
          ) : (
            <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>
              {viewError ? "Couldn't load the house view just now." : "The house macro view is updating."}
            </div>
          )}
        </section>
      )}

      {/* 3 — The plan (work shown). */}
      {(planBusy || plan) && (
        <div ref={planRef} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <SecHead>Your deployment plan</SecHead>
          {planBusy && !plan ? (
            <SkeletonBlock height={220} />
          ) : plan ? (
            <ResearchPlanCard result={plan} />
          ) : null}
        </div>
      )}

      {/* 4 — Refine — re-open the builder pre-filled with the last params, or
          quick tweak chips that adjust the params + re-run in place. */}
      {plan && plan.ok !== false && !plan.gated && lastParams && !planBusy && (
        <div ref={refineRef} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {!refineOpen ? (
            <section
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 10,
                padding: "14px 16px",
                background: "var(--card2)",
                border: "1px solid var(--border-soft, var(--border))",
                borderRadius: 12,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)" }}>
                  Not quite right? Adjust and re-run.
                </span>
                <button
                  type="button"
                  onClick={openRefine}
                  style={{
                    fontSize: "0.82rem",
                    fontWeight: 600,
                    color: "var(--accent-text, var(--accent))",
                    background: "transparent",
                    border: "none",
                    padding: "2px 0",
                    cursor: "pointer",
                    fontFamily: "inherit",
                  }}
                >
                  Refine ▾
                </button>
              </div>
              {/* Quick tweak chips. */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                <button type="button" className="dawoChip" onClick={tweakMoreNames}>
                  More names
                </button>
                {(["quality", "growth", "value", "balanced"] as DeployObjective[])
                  .filter((o) => o !== lastParams.objective)
                  .slice(0, 2)
                  .map((o) => (
                    <button key={o} type="button" className="dawoChip" onClick={() => tweakObjective(o)}>
                      Lean {o}
                    </button>
                  ))}
              </div>
            </section>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <SecHead>Refine the plan</SecHead>
              <DeployBuilder
                view={view}
                busy={planBusy}
                onBuild={runPlan}
                ctaLabel="Re-run plan"
                seed={{
                  amountUsd: lastParams.amountUsd,
                  sectors: lastParams.sectors,
                  objective: lastParams.objective,
                  phased: lastParams.phased,
                  mode: lastParams.mode,
                  seedKey: seedKeyRef.current + 1000, // distinct from ask seeds
                }}
              />
            </div>
          )}
        </div>
      )}

      {/* 4.5 — Pressure-test the plan (B3) before committing. On-demand; the
          backend Deploy Verification agent is ship-dark (returns unavailable
          until DEPLOY_VERIFY_AGENT_ENABLED), so the panel degrades quietly. */}
      {planIsBuildable && <DeployVerificationPanel plan={plan} />}

      {/* 5 — The capture (the wedge) — only once the plan has real names. */}
      {planIsBuildable && (
        <AllocationCapture items={captureItems} amountUsd={plan?.amount_usd ?? undefined} region={REGION} />
      )}

      {/* Standing research-not-advice footer */}
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5, paddingTop: 4 }}>
        Dawo supplies the macro case and the names; you author the allocation. This is research and a
        record-keeping tool, not investment advice, and Dawo never executes trades.
      </div>
    </div>
  );
}

/** Look up a goal's risk tolerance (not on the typed shape — read defensively,
 *  same as GoalFormPanel). */
function goalRiskFor(goals: InvestmentGoal[], id: number): string | null {
  const g = goals.find((x) => x.id === id);
  return g ? ((g as unknown as { risk_tolerance?: string }).risk_tolerance ?? null) : null;
}

/** Compose the condensed grounding one-liner from the regime + the plan's
 *  portfolio-fit (fills_gaps / concentration_warnings). Degrades to a regime-only
 *  line, then a generic line, so it always reads cleanly. */
function buildGroundingLine(view: MacroView | null, plan: ResearchPlanResult | null): string {
  const regime = (view?.regime || "").trim();
  const fit = plan?.portfolio_fit;
  const gaps = (fit?.fills_gaps || []).filter(Boolean).slice(0, 2);
  const conc = (fit?.concentration_warnings || []).filter(Boolean).slice(0, 1);

  const parts: string[] = [];
  if (regime) {
    parts.push(`Given the ${regime} regime`);
  } else {
    parts.push("Given Dawo's read of the regime");
  }

  const fitBits: string[] = [];
  if (gaps.length > 0) fitBits.push(`you're light on ${gaps.join(" and ")}`);
  if (conc.length > 0) fitBits.push(conc[0]);

  if (fitBits.length > 0) {
    return `${parts[0]} and your portfolio (${fitBits.join("; ")}), here's the direction Dawo proposes below.`;
  }
  return `${parts[0]}, here's the direction Dawo proposes below — screened, deep-dived, and weighted to fit what you already hold.`;
}
