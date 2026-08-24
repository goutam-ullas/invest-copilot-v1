"use client";

/**
 * The product, as one page.
 *
 * Everything is a view of a single plan at its current stage. That is the
 * whole answer to the complaint that started this: the old shell was a set
 * of tools behind tabs, and tools behind tabs have no memory of what you
 * were doing. A plan does.
 */

import React from "react";
import {
  createTransitionPlan,
  getEvidenceCoverage,
  getTransitionPlan,
  listTransitionPlans,
  setTransitionStage,
  type TransitionPlan,
} from "@/lib/client";
import { StageRail, STAGES, type StageKey } from "@/components/plan/StageRail";
import { PositionStage } from "@/components/plan/PositionStage";
import { ChoicesStage } from "@/components/plan/ChoicesStage";
import { CompareStage } from "@/components/plan/CompareStage";
import { TargetStage } from "@/components/plan/TargetStage";
import { PathStage } from "@/components/plan/PathStage";
import { TrackingStage } from "@/components/plan/TrackingStage";
import { ErrorNote } from "@/components/plan/shared";

export default function PlanPage() {
  const [plan, setPlan] = React.useState<TransitionPlan | null>(null);
  const [stage, setStage] = React.useState<StageKey>("position");
  const [countries, setCountries] = React.useState<{ country_iso: string; year_min: number; year_max: number }[]>([]);
  const [country, setCountry] = React.useState("USA");
  const [basis, setBasis] = React.useState<"real" | "nominal">("real");
  const [error, setError] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    let cancelled = false;

    getEvidenceCoverage()
      .then((res) => {
        if (cancelled) return;
        const ordered = [...res.countries].sort((a, b) => b.observations - a.observations);
        setCountries(ordered);
      })
      .catch(() => undefined);

    (async () => {
      try {
        const existing = await listTransitionPlans();
        const first = existing.plans[0];
        const loaded = first
          ? await getTransitionPlan(first.id)
          : await createTransitionPlan({ base_currency: "USD" });
        if (cancelled) return;
        setPlan(loaded.plan);
        setStage(loaded.plan.stage as StageKey);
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

  const goTo = React.useCallback(
    async (next: StageKey) => {
      setStage(next);
      if (!plan) return;
      const current = STAGES.findIndex((s) => s.key === plan.stage);
      const target = STAGES.findIndex((s) => s.key === next);
      // Only ever record forward progress: revisiting stage two after
      // choosing a target should not un-choose it.
      if (target > current) {
        try {
          const res = await setTransitionStage(plan.id, next);
          setPlan(res.plan);
        } catch {
          /* the stage is a bookmark, not a gate — a failed write is not fatal */
        }
      }
    },
    [plan]
  );

  /** The user's current mix, expressed in the same asset classes as a target,
   *  so the compare and target stages can seed from where they actually are. */
  const currentMix = React.useMemo<Record<string, number> | null>(() => {
    if (!plan?.position?.holdings?.length) return null;
    // Without server-side classification here, treat the snapshot as a single
    // equity block rather than inventing a split we cannot support.
    return { equity: 1, bond_long: 0, bill: 0 };
  }, [plan]);

  if (loading) {
    return <Shell><div style={{ color: "var(--muted)", padding: 60 }}>Loading your plan…</div></Shell>;
  }

  if (error || !plan) {
    return (
      <Shell>
        <div style={{ display: "grid", gap: 16, paddingTop: 40, maxWidth: 620 }}>
          <h1 style={{ fontSize: 22, margin: 0 }}>No portfolio yet</h1>
          <p style={{ color: "var(--text-2)", fontSize: 14, lineHeight: 1.7, margin: 0 }}>
            A plan starts from what you hold. Import a CSV or connect a broker, and this
            becomes a record of the decision rather than a blank form.
          </p>
          {error && <ErrorNote detail={error} />}
          <a href="/portfolio" style={{ color: "var(--accent)", fontSize: 14 }}>
            Import a portfolio →
          </a>
        </div>
      </Shell>
    );
  }

  const hasTarget = Boolean(plan.target?.weights);
  const currency = plan.base_currency;

  return (
    <Shell>
      <header style={{ display: "grid", gap: 6, paddingTop: 28, paddingBottom: 20 }}>
        <h1 style={{ fontSize: 15, fontWeight: 600, margin: 0, color: "var(--text-2)" }}>
          {plan.name}
        </h1>
      </header>

      <StageRail
        active={stage}
        reached={plan.stage as StageKey}
        hasTarget={hasTarget}
        onSelect={goTo}
      />

      <main style={{ paddingTop: 32, paddingBottom: 80 }}>
        {stage === "position" && plan.position && (
          <PositionStage
            position={plan.position}
            currency={currency}
            onOpenSymbol={(symbol) => {
              // Depth on a holding, not a separate destination: the full
              // research read opens for something you already own.
              window.location.href = `/#symbol/${symbol}`;
            }}
            onNext={() => goTo("choices")}
          />
        )}

        {stage === "choices" && (
          <ChoicesStage
            country={country}
            basis={basis}
            countries={countries}
            onCountryChange={setCountry}
            onBasisChange={setBasis}
            onNext={() => goTo("compare")}
          />
        )}

        {stage === "compare" && (
          <CompareStage
            country={country}
            basis={basis}
            currentMix={currentMix}
            onNext={() => goTo("target")}
          />
        )}

        {stage === "target" && (
          <TargetStage
            plan={plan}
            country={country}
            basis={basis}
            currentMix={currentMix}
            onSaved={(saved) => {
              setPlan(saved);
              setStage("path");
            }}
          />
        )}

        {stage === "path" && (
          <PathStage planId={plan.id} currency={currency} onNext={() => goTo("tracking")} />
        )}

        {stage === "tracking" && <TrackingStage plan={plan} currency={currency} />}
      </main>
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ minHeight: "100vh", background: "var(--bg)", color: "var(--text)" }}>
      <div style={{ maxWidth: 1080, margin: "0 auto", padding: "0 24px" }}>{children}</div>
    </div>
  );
}
