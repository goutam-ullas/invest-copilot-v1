"use client";

/**
 * DeployScreen — Macro Research Desk, Track B: the dedicated "Macro View →
 * Deploy" surface (the founder-chosen marquee). The top-down decision flow for
 * the "I just freed up capital / got a bonus — where do I deploy?" moment,
 * ending in a CAPTURED allocation conviction (feeds ACC).
 *
 * One scroll, top to bottom:
 *   1. MacroViewRead   — the house macro view as a decision-read (the regime +
 *                        where Dawo differs from consensus + where to lean).
 *   2. DeployBuilder   — amount + sectors (prefilled from lean_into) + objective
 *                        + phased toggle → "Build my deployment plan".
 *   3. ResearchPlanCard — the plan (work shown): allocation, phasing, fit, steps.
 *   4. AllocationCapture — "what's your call?" → one because → N convictions.
 *
 * useRedesign()-gated by the caller (AppLayout mounts this only for the deploy
 * surface). Research-not-advice throughout: Dawo supplies the macro case + the
 * names; the user authors the call. Robust to missing data (graceful empty /
 * loading / Pro-gate states) — the preview demo-bootstrap is flaky, so every
 * section degrades cleanly.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { getMacroView, runResearchPlan } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { MacroView } from "@/lib/types";
import { ResearchPlanCard, type ResearchPlanResult } from "@/components/chat/ResearchPlanCard";
import { MacroViewRead } from "./MacroViewRead";
import { DeployBuilder, type DeployBuilderState } from "./DeployBuilder";
import { AllocationCapture, type AllocationCaptureItem } from "./AllocationCapture";

const REGION = "us";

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
        Freed up cash, or a bonus to put to work? Start from Dawo&apos;s read of the regime, build a
        plan, then author your call. Top-down — the macro view down to the names.
      </p>
    </header>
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

export function DeployScreen() {
  const [view, setView] = useState<MacroView | null>(null);
  const [viewLoading, setViewLoading] = useState(true);
  const [viewError, setViewError] = useState(false);

  const [plan, setPlan] = useState<ResearchPlanResult | null>(null);
  const [planBusy, setPlanBusy] = useState(false);

  const builderRef = useRef<HTMLDivElement | null>(null);
  const planRef = useRef<HTMLDivElement | null>(null);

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

  useEffect(() => {
    trackEvent("deploy_surface_opened", { has_macro_view: !!view });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const scrollTo = (ref: React.RefObject<HTMLDivElement | null>) => {
    requestAnimationFrame(() => ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
  };

  const handleBuild = useCallback(async (state: DeployBuilderState) => {
    const sectors = state.sectors.filter(Boolean);
    if (sectors.length === 0) return;
    setPlanBusy(true);
    setPlan(null);
    // Build the screen_query from the chosen sectors + objective.
    const obj = state.objective === "balanced" ? "balanced quality" : `${state.objective}`;
    const screen_query = `high quality ${obj} names in ${sectors.join(", ")}`;
    trackEvent("deploy_plan_requested", {
      sector_count: sectors.length,
      objective: state.objective,
      phased: state.phased,
      amount_usd: state.amountUsd || 0,
    });
    try {
      const res = await runResearchPlan({
        screen_query,
        amount_usd: state.amountUsd ?? undefined,
        objective: state.objective,
        phased: state.phased,
        top_n: 6,
      });
      setPlan(res);
      scrollTo(planRef);
    } finally {
      setPlanBusy(false);
    }
  }, []);

  // The capture items come from the plan's allocation (symbol + plan weight).
  const captureItems: AllocationCaptureItem[] = (plan?.allocation || [])
    .map((a) => ({ symbol: a.symbol, pct: Number(a.pct_of_plan) || 0 }))
    .filter((it) => it.symbol);

  const planIsBuildable = !!plan && plan.ok !== false && !plan.gated && captureItems.length > 0;

  return (
    <div style={{ padding: "20px 22px 64px", maxWidth: 820, margin: "0 auto", display: "flex", flexDirection: "column", gap: 22 }}>
      <ScreenHeader />

      {/* 1 — Macro view as a decision-read */}
      {viewLoading ? (
        <SkeletonBlock height={300} />
      ) : view ? (
        <MacroViewRead view={view} onJumpToBuilder={() => scrollTo(builderRef)} />
      ) : (
        // No macro view yet — graceful "house view updating" state. Builder still works.
        <section
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            padding: "20px 22px",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 14,
          }}
        >
          <div className="rd-sechead" style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}>
            The regime, and where to lean
          </div>
          <div style={{ fontSize: "0.95rem", color: "var(--text)", fontWeight: 600 }}>
            {viewError ? "Couldn't load the house view just now." : "The house macro view is updating."}
          </div>
          <div style={{ fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 }}>
            You can still build a deployment plan below — name the sectors you want to lean into and
            Dawo will screen, deep-dive, and show its work.
          </div>
        </section>
      )}

      {/* 2 — The deploy builder */}
      <div ref={builderRef}>
        <DeployBuilder view={view} busy={planBusy} onBuild={handleBuild} />
      </div>

      {/* 3 — The plan (work shown) */}
      {(planBusy || plan) && (
        <div ref={planRef} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div className="rd-sechead" style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}>
            Your deployment plan
          </div>
          {planBusy && !plan ? (
            <SkeletonBlock height={220} />
          ) : plan ? (
            <ResearchPlanCard result={plan} />
          ) : null}
        </div>
      )}

      {/* 4 — The capture (the wedge) — only once the plan has real names */}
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
