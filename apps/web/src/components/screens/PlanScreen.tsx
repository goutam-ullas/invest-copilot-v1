"use client";

/**
 * The transition flow, as a screen inside the app shell.
 *
 * This used to be a standalone page with its own centred container, which is
 * why it read as a different product bolted on beside the real one. It now
 * lives where every other surface lives — same shell, same rail, same chat
 * panel alongside — so the Ask Dawo rail can be pointed at the stage you are
 * actually on, and so moving between a holding's research and the plan that
 * holding belongs to is one continuous thing.
 *
 * The stage rail stays. It is the one piece of navigation this flow adds, and
 * it is doing different work from the app rail: the app rail says which
 * surface you are on, the stage rail says how far through a single decision
 * you have got.
 */

import React from "react";
import {
  createTransitionPlan,
  getTransitionPlan,
  listTransitionPlans,
  setTransitionStage,
  type TransitionPlan,
} from "@/lib/client";
import { StageRail, STAGES, type StageKey } from "@/components/plan/StageRail";
import { LabStage } from "@/components/plan/LabStage";
import { PositionHeadline } from "@/components/plan/PositionHeadline";
import { PolicyStage } from "@/components/plan/PolicyStage";
import { PathStage } from "@/components/plan/PathStage";
import { TrackingStage } from "@/components/plan/TrackingStage";
import { ErrorNote } from "@/components/plan/shared";
import {
  clearTaxCostMapFocus,
  hasTaxCostMapFocus,
  isTaxCostMapHash,
  TAX_COST_MAP_FOCUS_EVENT,
  TAX_COST_MAP_SELECTOR,
} from "@/lib/taxCostFocus";

export function PlanScreen({
  onOpenResearch,
  onUploadCSV,
  onConnectBroker,
  onAskDawo,
}: {
  onOpenResearch?: (symbol: string) => void;
  onUploadCSV?: () => void;
  onConnectBroker?: () => void;
  onAskDawo?: (prompt: string) => void;
}) {
  const [plan, setPlan] = React.useState<TransitionPlan | null>(null);
  const [stage, setStage] = React.useState<StageKey>("lab");
  // The point a user said "start from this" on, carried into Build so the
  // sliders open where they were looking rather than at a default.
  const [seedPoint, setSeedPoint] = React.useState<string | null>(null);
  // A mix built by hand, carried into Target so it can be committed as one.
  const [pendingMix, setPendingMix] = React.useState<{ weights: Record<string, number>; label?: string } | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);
  const [focusTaxCostMap, setFocusTaxCostMap] = React.useState(() => hasTaxCostMapFocus() || isTaxCostMapHash());
  const rootRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const shouldFocusTaxCostMap = hasTaxCostMapFocus() || isTaxCostMapHash();
        const existing = await listTransitionPlans();
        const first = existing.plans[0];
        const loaded = first
          ? await getTransitionPlan(first.id)
          : await createTransitionPlan({ base_currency: "USD" });
        if (cancelled) return;
        setPlan(loaded.plan);
        setStage(shouldFocusTaxCostMap ? "lab" : loaded.plan.stage as StageKey);
        setFocusTaxCostMap(shouldFocusTaxCostMap);
      } catch (err) {
        if (!cancelled) setError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    const onFocusTaxCostMap = () => {
      setStage("lab");
      setFocusTaxCostMap(true);
    };
    window.addEventListener(TAX_COST_MAP_FOCUS_EVENT, onFocusTaxCostMap);
    return () => window.removeEventListener(TAX_COST_MAP_FOCUS_EVENT, onFocusTaxCostMap);
  }, []);

  React.useEffect(() => {
    if (!focusTaxCostMap || loading || stage !== "lab") return;
    let cancelled = false;
    let attempts = 0;
    let timeout: number | null = null;

    const tryFocus = () => {
      if (cancelled) return;
      const root = rootRef.current;
      const rootVisible = Boolean(root && root.getClientRects().length > 0 && window.getComputedStyle(root).display !== "none");
      const target = rootVisible ? root!.querySelector<HTMLElement>(TAX_COST_MAP_SELECTOR) : null;
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
        window.setTimeout(() => {
          if (!cancelled) target.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 180);
        try {
          target.focus({ preventScroll: true });
        } catch {
          /* focus is only an accessibility affordance */
        }
        clearTaxCostMapFocus();
        setFocusTaxCostMap(false);
        return;
      }
      attempts += 1;
      if (attempts < 120) {
        timeout = window.setTimeout(tryFocus, 100);
      } else {
        setFocusTaxCostMap(false);
      }
    };

    timeout = window.setTimeout(tryFocus, 80);
    return () => {
      cancelled = true;
      if (timeout != null) window.clearTimeout(timeout);
    };
  }, [focusTaxCostMap, loading, stage]);

  const goTo = React.useCallback(
    async (next: StageKey) => {
      setStage(next);
      if (!plan) return;
      const current = STAGES.findIndex((s) => s.key === plan.stage);
      const target = STAGES.findIndex((s) => s.key === next);
      // Only forward progress is recorded: revisiting the evidence after
      // choosing a target must not un-choose it.
      if (target > current) {
        try {
          setPlan((await setTransitionStage(plan.id, next)).plan);
        } catch {
          /* the stage is a bookmark, not a gate — a failed write is not fatal */
        }
      }
    },
    [plan]
  );

  if (loading && focusTaxCostMap) {
    return (
      <Frame>
        <div ref={rootRef} data-plan-screen>
          <PositionHeadline taxMapOnly onSetLimit={(weight) => {
            try { sessionStorage.setItem("dawo_pending_name_limit", String(Math.round(weight * 100))); } catch { /* ignore */ }
            setStage("target");
          }} />
        </div>
      </Frame>
    );
  }

  if (loading) {
    return <Frame><div style={{ color: "var(--muted)", padding: 48 }}>Loading your plan…</div></Frame>;
  }

  if (error || !plan) {
    return (
      <Frame>
        <div style={{ display: "grid", gap: 16, maxWidth: 620, paddingTop: 24 }}>
          <h2 style={{ fontSize: 20, margin: 0, color: "var(--text)" }}>No portfolio yet</h2>
          <p style={{ color: "var(--text-2)", fontSize: 14, lineHeight: 1.7, margin: 0 }}>
            A plan starts from what you hold. Import a CSV or connect a broker, and this
            becomes a record of the decision rather than a blank form.
          </p>
          {error && <ErrorNote detail={error} />}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            {onUploadCSV && (
              <button type="button" onClick={onUploadCSV} style={cta}>Import a CSV</button>
            )}
            {onConnectBroker && (
              <button type="button" onClick={onConnectBroker} style={{ ...cta, background: "transparent", color: "var(--accent)", border: "1px solid var(--border)" }}>
                Connect a broker
              </button>
            )}
          </div>
        </div>
      </Frame>
    );
  }

  const hasTarget = Boolean(plan.target?.weights);

  return (
    <Frame>
      <div ref={rootRef} data-plan-screen>
      <StageRail
        active={stage}
        reached={plan.stage as StageKey}
        hasTarget={hasTarget}
        onSelect={goTo}
      />

      <div style={{ paddingTop: 28, paddingBottom: 64 }}>
        {/* What you own, and the one next thing — above the stages, because
            both are true regardless of which stage you are looking at, and
            because the concentration sentence is the reason most of these
            people are here at all. */}
        {stage === "lab" && (
          <div style={{ marginBottom: 22 }}>
            <PositionHeadline onSetLimit={(weight) => {
              // The headline's figure becomes the policy's limit (register 34):
              // pending until the person records it at the policy stage.
              try { sessionStorage.setItem("dawo_pending_name_limit", String(Math.round(weight * 100))); } catch { /* ignore */ }
              goTo("target");
            }} onAct={(step) => {
              if (step === "policy" || step === "target") goTo("target");
              else if (step === "path" || step === "review") goTo("path");
            }} />
          </div>
        )}
        {stage === "lab" && (
          <LabStage
            seedPoint={seedPoint}
            planId={plan.id}
            currency={plan.base_currency}
            onFreeze={setPendingMix}
            onNext={() => goTo("target")}
          />
        )}
        {stage === "target" && (
          <PolicyStage
            plan={plan}
            pendingMix={pendingMix}
            onSaved={setPlan}
            onNext={() => goTo("path")}
          />
        )}
        {stage === "path" && (
          <PathStage planId={plan.id} currency={plan.base_currency} onNext={() => goTo("tracking")} />
        )}
        {stage === "tracking" && <TrackingStage plan={plan} currency={plan.base_currency} />}
      </div>
      </div>
    </Frame>
  );
}

/** The content column already provides the scroll and the chrome; this just
 *  sets the reading measure so long prose does not run the full width. */
function Frame({ children }: { children: React.ReactNode }) {
  // `--view-inset`, not a literal 16 — this is the same distance from the left
  // edge that Today's and Portfolio's headers use, and the four were drifting
  // because each screen set it independently.
  return (
    <div style={{ padding: "0 var(--view-inset) 16px", maxWidth: 1100 }}>{children}</div>
  );
}

const cta: React.CSSProperties = {
  appearance: "none",
  background: "var(--accent)",
  color: "#fff",
  border: "none",
  borderRadius: 8,
  padding: "10px 16px",
  fontSize: 13.5,
  fontWeight: 600,
  cursor: "pointer",
};
