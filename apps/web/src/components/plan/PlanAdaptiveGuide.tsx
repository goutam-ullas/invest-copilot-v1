"use client";

import React from "react";
import type { TransitionPath, TransitionPlan, TransitionRoute, TrueConcentration } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { StageKey } from "./StageRail";
import { Card, money, pct } from "./shared";

export type TaxCostSignal = {
  status?: string | null;
  lotCoverage?: number | null;
  unmappedValue?: number | null;
  currency?: string | null;
};

export type DecisionRecordSignal = {
  hasRecord: boolean;
  authoredRevisitCount?: number;
};

type GuideFact = {
  label: string;
  value: string;
  tone?: "accent" | "good" | "warn" | "bad";
};

function routeCost(route: TransitionRoute): number | null {
  const cost = route.total_cost_of_route ?? route.total_estimated_tax;
  return typeof cost === "number" && Number.isFinite(cost) ? cost : null;
}

function routeLabel(route: TransitionRoute | null): string {
  if (!route) return "not priced";
  return route.years <= 1 ? "all at once" : `${route.years} years`;
}

function routeSummary(path: TransitionPath | null, currency: string): { text: string; tone?: GuideFact["tone"] } {
  if (!path) return { text: "not priced" };
  if (path.already_at_target) return { text: "already at target", tone: "good" };
  const priced = path.routes
    .map((route) => ({ route, cost: routeCost(route) }))
    .filter((entry): entry is { route: TransitionRoute; cost: number } => entry.cost != null);
  if (priced.length === 0) return { text: "cost not estimated", tone: "warn" };
  const cheapest = priced.reduce((best, entry) => (entry.cost < best.cost ? entry : best), priced[0]);
  const fastest = priced.find((entry) => entry.route.years <= 1) ?? priced[0];
  if (cheapest.route.years === fastest.route.years) {
    return { text: `${routeLabel(cheapest.route)} is lowest cost`, tone: "good" };
  }
  const spread = Math.abs((fastest.cost ?? 0) - cheapest.cost);
  return { text: `${money(spread, currency)} saved by staging`, tone: "accent" };
}

function dataQualityText(tax: TaxCostSignal | null, currency: string): { value: string; tone?: GuideFact["tone"] } | null {
  if (!tax?.status) return null;
  if (tax.status === "pass") return { value: `${pct(tax.lotCoverage, 0)} lot coverage`, tone: "good" };
  if ((tax.lotCoverage ?? 0) < 0.25 || tax.status === "missing_lots") {
    return { value: `${money(tax.unmappedValue ?? null, tax.currency ?? currency)} unmapped`, tone: "bad" };
  }
  return { value: `${pct(tax.lotCoverage, 0)} lot coverage`, tone: "warn" };
}

function exposureFrame(concentration: TrueConcentration | null): { value: string; tone?: GuideFact["tone"] } {
  if (!concentration?.ok) return { value: "portfolio first" };
  if (concentration.notable && concentration.symbol) return { value: "single-name risk", tone: "warn" };
  if (concentration.all_pooled) return { value: "fund mix", tone: "accent" };
  return { value: "hold or mix", tone: "good" };
}

function targetText(plan: TransitionPlan, pendingMix?: { weights: Record<string, number>; label?: string } | null): string {
  if (pendingMix?.weights) return "draft mix selected";
  if (plan.target?.risk_point) return plan.target.risk_point;
  if (plan.target?.weights) return plan.target.name || "target mix";
  return "not chosen";
}

function targetTone(plan: TransitionPlan, pendingMix?: { weights: Record<string, number>; label?: string } | null): GuideFact["tone"] {
  return pendingMix?.weights || plan.target?.weights ? "accent" : "warn";
}

function stageCopy({
  stage,
  plan,
  concentration,
  route,
  taxCost,
  decisionRecord,
}: {
  stage: StageKey;
  plan: TransitionPlan;
  concentration: TrueConcentration | null;
  route: TransitionPath | null;
  taxCost: TaxCostSignal | null;
  decisionRecord: DecisionRecordSignal;
}): { title: string; body: string; next: string } {
  const hasConcentratedName = Boolean(concentration?.notable && concentration.symbol);
  const weakTaxData = Boolean(taxCost?.status && taxCost.status !== "pass");
  if (stage === "lab") {
    if (hasConcentratedName && weakTaxData) {
      return {
        title: "Make the exposure measurable before choosing the move.",
        body: "This portfolio has a concentrated name, but tax-lot coverage limits how precise the sale math can be. Exposure should lead with the all-in position and what data is missing.",
        next: "Use the tax-cost map, then either set a name limit or improve missing lot history.",
      };
    }
    if (hasConcentratedName) {
      return {
        title: "Start from the actual concentration, not a generic mix.",
        body: "The useful question is whether this one company should stay this large, and what reducing it would cost after tax.",
        next: "Pick a limit or build the target mix you want Dawo to price.",
      };
    }
    return {
      title: "Decide whether this is a mix plan or a hold/watch record.",
      body: "No single-company problem is currently dominating the screen, so the workflow should stay open: asset mix, tax timing, or simply recording a decision to watch.",
      next: "Use the lab if the asset mix should change, or save a watch decision if it should not.",
    };
  }
  if (stage === "target") {
    return {
      title: plan.target?.weights ? "Confirm the destination before route pricing." : "Choose the thing Dawo should price.",
      body: hasConcentratedName
        ? "A target can be a single-company limit, a new asset mix, or a hold/watch choice. The right one depends on the exposure problem shown in this portfolio."
        : "The target should express the user's chosen destination, not Dawo's recommendation. Route pricing only starts once that destination is explicit.",
      next: "Choose the target constraint, then price the tax and timing route.",
    };
  }
  if (stage === "path") {
    if (route?.already_at_target) {
      return {
        title: "The target already matches the priced book.",
        body: "There is no transition to optimize under this target. If the concern is still real, it is probably a single-name limit, missing data, or a watch-only decision.",
        next: "Add the missing constraint or save the hold/watch decision.",
      };
    }
    return {
      title: "Let the route facts choose what matters.",
      body: route
        ? "The route is now specific to this portfolio: lot timing, tax drag, wash-sale constraints, currency, and cross-border rules can all change which path is sensible."
        : "A route needs a saved target before Dawo can price the cost, timing, and execution constraints.",
      next: "Choose the route logic you are willing to live with, then save the decision.",
    };
  }
  return {
    title: decisionRecord.hasRecord ? "Turn the saved decision into a live watch list." : "Write the record while the route is fresh.",
    body: "Save & Watch should translate the chosen target and route into conditions that bring the user back: drift, grants, lots, tax windows, thesis changes, and missing data becoming available.",
    next: decisionRecord.hasRecord ? "Monitor the due and upcoming triggers." : "Save the reason and at least one revisit condition.",
  };
}

export function PlanAdaptiveGuide({
  stage,
  plan,
  pendingMix,
  concentration,
  taxCost,
  route: routePath,
  decisionRecord,
}: {
  stage: StageKey;
  plan: TransitionPlan;
  pendingMix?: { weights: Record<string, number>; label?: string } | null;
  concentration: TrueConcentration | null;
  taxCost: TaxCostSignal | null;
  route: TransitionPath | null;
  decisionRecord: DecisionRecordSignal;
}) {
  const frame = exposureFrame(concentration);
  const route = routeSummary(routePath, plan.base_currency);
  const data = dataQualityText(taxCost, plan.base_currency);
  const copy = stageCopy({ stage, plan, concentration, route: routePath, taxCost, decisionRecord });
  const facts: GuideFact[] = [
    { label: "Frame", value: frame.value, tone: frame.tone },
    concentration?.ok && concentration.symbol
      ? { label: "Largest name", value: `${concentration.symbol} ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)}`, tone: concentration.notable ? "warn" : "good" }
      : null,
    data ? { label: "Data", value: data.value, tone: data.tone } : null,
    { label: "Target", value: targetText(plan, pendingMix), tone: targetTone(plan, pendingMix) },
    { label: "Route", value: route.text, tone: route.tone },
    { label: "Watch", value: decisionRecord.hasRecord ? `${decisionRecord.authoredRevisitCount ?? 0} written` : "not saved", tone: decisionRecord.hasRecord ? "good" : "warn" },
  ].filter(Boolean) as GuideFact[];

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 6 }}>
          <div style={TYPE.microLabel}>Portfolio-aware workflow</div>
          <div style={{ ...TYPE.bodyStrong, fontSize: "1rem", lineHeight: 1.38 }}>{copy.title}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.6, maxWidth: "76ch" }}>{copy.body}</div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {facts.map((fact) => (
            <div key={fact.label} style={factPill(fact.tone)}>
              <span>{fact.label}</span>
              <b>{fact.value}</b>
            </div>
          ))}
        </div>
        <div style={{ ...TYPE.caption, lineHeight: 1.5, color: "var(--accent-text)", fontWeight: 650 }}>
          {copy.next}
        </div>
      </div>
    </Card>
  );
}

function factPill(tone?: GuideFact["tone"]): React.CSSProperties {
  const color =
    tone === "good" ? "var(--tone-good)"
      : tone === "warn" ? "var(--tone-warn)"
        : tone === "bad" ? "var(--tone-bad)"
          : tone === "accent" ? "var(--accent-text)"
            : "var(--text-2)";
  const background =
    tone === "good" ? "var(--tone-good-bg-1)"
      : tone === "warn" ? "var(--tone-warn-bg)"
        : tone === "bad" ? "var(--tone-bad-bg)"
          : tone === "accent" ? "var(--accent-bg, rgba(26,143,212,0.12))"
            : "var(--card2)";
  return {
    display: "flex",
    gap: 6,
    alignItems: "baseline",
    border: "1px solid var(--border)",
    borderRadius: 999,
    padding: "5px 9px",
    background,
    color,
    fontSize: "0.72rem",
  };
}
