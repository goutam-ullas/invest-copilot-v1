"use client";

import React from "react";
import type { TransitionPath, TransitionPlan, TransitionRoute, TrueConcentration } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { StageKey } from "./StageRail";
import { Card, money, pct } from "./shared";
import type { WorkspacePlanRead, WorkspaceRead } from "@/lib/workspaceOrganizer";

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

export type PlanGuideAction = {
  label: string;
  onClick: () => void;
  disabled?: boolean;
};

type GuideFact = {
  label: string;
  value: string;
  state?: "fact" | "needed" | "done" | "issue" | "active";
};

function routeCost(route: TransitionRoute): number | null {
  const cost = route.total_cost_of_route ?? route.total_estimated_tax;
  return typeof cost === "number" && Number.isFinite(cost) ? cost : null;
}

function routeLabel(route: TransitionRoute | null): string {
  if (!route) return "not priced";
  return route.years <= 1 ? "all at once" : `${route.years} years`;
}

function routeSummary(path: TransitionPath | null, currency: string): { text: string; state?: GuideFact["state"] } {
  if (!path) return { text: "waits for target", state: "needed" };
  if (path.already_at_target) return { text: "already at target", state: "done" };
  const priced = path.routes
    .map((route) => ({ route, cost: routeCost(route) }))
    .filter((entry): entry is { route: TransitionRoute; cost: number } => entry.cost != null);
  if (priced.length === 0) return { text: "cost not estimated", state: "issue" };
  const cheapest = priced.reduce((best, entry) => (entry.cost < best.cost ? entry : best), priced[0]);
  const fastest = priced.find((entry) => entry.route.years <= 1) ?? priced[0];
  if (cheapest.route.years === fastest.route.years) {
    return { text: `${routeLabel(cheapest.route)} is lowest cost`, state: "done" };
  }
  const spread = Math.abs((fastest.cost ?? 0) - cheapest.cost);
  return { text: `${money(spread, currency)} saved by staging`, state: "active" };
}

function dataQualityText(tax: TaxCostSignal | null, currency: string): { value: string; state?: GuideFact["state"] } | null {
  if (!tax?.status) return null;
  if (tax.status === "pass") return { value: `${pct(tax.lotCoverage, 0)} lot coverage`, state: "done" };
  if ((tax.lotCoverage ?? 0) < 0.25 || tax.status === "missing_lots") {
    return { value: `${money(tax.unmappedValue ?? null, tax.currency ?? currency)} unmapped`, state: "issue" };
  }
  return { value: `${pct(tax.lotCoverage, 0)} lot coverage`, state: "needed" };
}

function exposureFrame(concentration: TrueConcentration | null): { value: string; state?: GuideFact["state"] } {
  if (!concentration?.ok) return { value: "portfolio first", state: "needed" };
  if (concentration.notable && concentration.symbol) return { value: "large position", state: "active" };
  if (concentration.all_pooled) return { value: "fund mix", state: "fact" };
  return { value: "balanced", state: "done" };
}

function targetText(plan: TransitionPlan, pendingMix?: { weights: Record<string, number>; label?: string } | null): string {
  if (pendingMix?.weights) return "draft mix selected";
  if (plan.target?.risk_point) return plan.target.risk_point;
  if (plan.target?.weights) return plan.target.name || "target mix";
  return "needs a destination";
}

function targetState(plan: TransitionPlan, pendingMix?: { weights: Record<string, number>; label?: string } | null): GuideFact["state"] {
  return pendingMix?.weights || plan.target?.weights || plan.target?.risk_point ? "active" : "needed";
}

function concentrationWeight(concentration: TrueConcentration | null): number | null {
  const weight = concentration?.combined_weight ?? concentration?.broker_weight;
  return typeof weight === "number" && Number.isFinite(weight) ? weight : null;
}

function positionLabel(concentration: TrueConcentration | null): string {
  if (concentration?.ok && concentration.symbol) {
    const weight = concentrationWeight(concentration);
    return weight != null ? `${concentration.symbol} ${pct(weight, 1)}` : concentration.symbol;
  }
  return "portfolio";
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
  const symbol = concentration?.symbol ?? "This position";
  const weight = concentrationWeight(concentration);
  const weightText = weight != null ? pct(weight, 1) : "a large share";
  if (stage === "lab") {
    if (hasConcentratedName && weakTaxData) {
      return {
        title: `Your largest position, ${symbol}, is ${weightText} of this portfolio. Make the tax picture usable before choosing the move.`,
        body: "First make sure the lots Dawo can see are enough to estimate what selling would cost. Then use the target-size control to see the impact of each possible size.",
        next: "Next: choose the size you would still be comfortable owning and read the live impact before pricing the route.",
      };
    }
    if (hasConcentratedName) {
      return {
        title: `Your largest position, ${symbol}, is ${weightText} of this portfolio. Decide how much of that is intentional.`,
        body: "Start with the all-in exposure, including direct holdings, grants, and fund look-through when available. As you choose a target size, Dawo shows the dollars, tax, evidence, and hidden related exposure that change with it.",
        next: "Next: choose the intentional size, then test whether the rest of the portfolio should stay, fund an add, or receive a trim.",
      };
    }
    return {
      title: "No single position is dominating. Decide whether anything actually needs to change.",
      body: "If the current mix still fits, this can become a monitored decision. If it does not, choose the target Dawo should price before looking at the route.",
      next: "Next: shape the portfolio target, or record a hold decision when no trade is needed.",
    };
  }
  if (stage === "target") {
    return {
      title: plan.target?.weights ? "The target is set. Check that it matches the decision you want priced." : hasConcentratedName ? `Choose how large ${symbol} should be after this move.` : "Choose the portfolio you want Dawo to price.",
      body: hasConcentratedName
        ? "Use a single-company limit when the problem is one name. Use a target mix only when the whole portfolio should change."
        : "The target is the user's chosen destination, not Dawo's recommendation. Route pricing only starts once that destination is explicit.",
      next: "Next: save the target so Route can price tax, timing, and constraints.",
    };
  }
  if (stage === "path") {
    if (route?.already_at_target) {
      return {
        title: "The current portfolio already matches that target.",
        body: hasConcentratedName
          ? `If ${symbol} still feels too large, add a single-name limit to the target rather than changing the whole mix.`
          : "There is no transition to optimize under this target. If the concern is still real, it may be a monitor-only decision.",
        next: "Next: adjust the target, or save the hold decision and its revisit conditions.",
      };
    }
    return {
      title: hasConcentratedName ? `Now compare the real paths from ${symbol} today to your target.` : "Now compare the real paths from today to your target.",
      body: route
        ? "The route is specific to this portfolio: lot timing, tax drag, wash-sale constraints, currency, and personal rules can all change which path is sensible."
        : "A route needs a saved target before Dawo can price the cost, timing, and execution constraints.",
      next: "Choose the route logic you are willing to live with, then save the decision.",
    };
  }
  return {
    title: decisionRecord.hasRecord ? "This decision is recorded and monitored." : "Save why this route is acceptable, not just what it costs.",
    body: hasConcentratedName
      ? `Write the reason for the ${symbol} decision and the conditions that should bring it back: drift, grants, lot dates, tax windows, thesis changes, or missing data becoming available.`
      : "Write the reason for the decision and the conditions that should bring it back: drift, tax windows, thesis changes, or missing data becoming available.",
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
  primaryAction,
  secondaryAction,
  routeChoice,
  workspacePlan,
  workspaceRead,
  workspaceReasonHidden = false,
  onHideWorkspaceReason,
  onShowWorkspaceReason,
  onAskWorkspaceRead,
}: {
  stage: StageKey;
  plan: TransitionPlan;
  pendingMix?: { weights: Record<string, number>; label?: string } | null;
  concentration: TrueConcentration | null;
  taxCost: TaxCostSignal | null;
  route: TransitionPath | null;
  decisionRecord: DecisionRecordSignal;
  primaryAction?: PlanGuideAction | null;
  secondaryAction?: PlanGuideAction | null;
  routeChoice?: { years: number; label: string; totalCost?: number | null } | null;
  workspacePlan?: WorkspacePlanRead | null;
  workspaceRead?: WorkspaceRead | null;
  workspaceReasonHidden?: boolean;
  onHideWorkspaceReason?: () => void;
  onShowWorkspaceReason?: () => void;
  onAskWorkspaceRead?: () => void;
}) {
  const frame = exposureFrame(concentration);
  const route = routeSummary(routePath, plan.base_currency);
  const data = dataQualityText(taxCost, plan.base_currency);
  const copy = workspacePlan ?? stageCopy({ stage, plan, concentration, route: routePath, taxCost, decisionRecord });
  const facts: GuideFact[] = [
    { label: "Frame", value: frame.value, state: frame.state },
    concentration?.ok && concentration.symbol
      ? { label: "Position", value: positionLabel(concentration), state: concentration.notable ? "active" : "done" }
      : null,
    data ? { label: "Tax data", value: data.value, state: data.state } : null,
    { label: "Target", value: targetText(plan, pendingMix), state: targetState(plan, pendingMix) },
    { label: "Route", value: routeChoice ? routeChoice.label : route.text, state: routeChoice ? "done" : route.state },
    { label: "Monitor", value: decisionRecord.hasRecord ? `${decisionRecord.authoredRevisitCount ?? 0} conditions` : "needs record", state: decisionRecord.hasRecord ? "done" : "needed" },
  ].filter(Boolean) as GuideFact[];

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 6 }}>
          <div style={{ ...TYPE.bodyStrong, fontSize: "1rem", lineHeight: 1.38 }}>{copy.title}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.6, maxWidth: "76ch" }}>{copy.body}</div>
        </div>
        {workspacePlan?.reason && workspaceReasonHidden && (
          <button
            type="button"
            onClick={onShowWorkspaceReason}
            style={{
              justifySelf: "start",
              appearance: "none",
              border: "1px solid var(--border-soft)",
              background: "transparent",
              color: "var(--text-2)",
              borderRadius: 999,
              padding: "4px 9px",
              fontSize: "0.7rem",
              fontWeight: 700,
              cursor: "pointer",
            }}
          >
            Show Dawo's reason
          </button>
        )}
        {workspacePlan?.reason && !workspaceReasonHidden && (
          <div style={{
            border: "1px solid var(--border-soft)",
            borderRadius: 8,
            background: "var(--card2)",
            color: "var(--text-2)",
            padding: "8px 10px",
            fontSize: "0.78rem",
            lineHeight: 1.45,
            display: "flex",
            justifyContent: "space-between",
            gap: 10,
            alignItems: "center",
            flexWrap: "wrap",
          }}>
            <span>Dawo's reason: {workspacePlan.reason}</span>
            {onHideWorkspaceReason && (
              <button
                type="button"
                onClick={onHideWorkspaceReason}
                style={{
                  appearance: "none",
                  border: "1px solid var(--border-soft)",
                  background: "transparent",
                  color: "var(--text-2)",
                  borderRadius: 999,
                  padding: "2px 7px",
                  fontSize: "0.68rem",
                  fontWeight: 700,
                  cursor: "pointer",
                }}
              >
                Not now
              </button>
            )}
          </div>
        )}
        {workspaceRead && (
          <div style={{
            border: "1px solid var(--border-soft)",
            borderRadius: 8,
            background: "var(--card2)",
            padding: "10px",
            display: "grid",
            gap: 9,
          }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "flex-start", flexWrap: "wrap" }}>
              <div style={{ display: "grid", gap: 4, flex: "1 1 360px", minWidth: 240 }}>
                <div style={{ ...TYPE.bodyStrong, fontSize: "0.88rem", lineHeight: 1.35 }}>
                  {workspaceRead.headline}
                </div>
                <div style={{ ...TYPE.caption, lineHeight: 1.5, maxWidth: "76ch" }}>
                  {workspaceRead.summary}
                </div>
                <div style={{ ...TYPE.caption, lineHeight: 1.45, color: "var(--muted)" }}>
                  {workspaceRead.next}
                </div>
              </div>
              {onAskWorkspaceRead && (
                <button
                  type="button"
                  onClick={onAskWorkspaceRead}
                  style={{
                    ...guideActionSecondary,
                    borderColor: "var(--accent-border, rgba(26,143,212,0.32))",
                    color: "var(--accent-text)",
                    whiteSpace: "nowrap",
                  }}
                >
                  Ask Dawo
                </button>
              )}
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {workspaceRead.insights.slice(0, 3).map((insight) => (
                <div key={`${insight.label}:${insight.value}`} title={insight.detail} style={workspaceInsightPill(insight.tone)}>
                  <span>{insight.label}</span>
                  <b>{insight.value}</b>
                </div>
              ))}
            </div>
          </div>
        )}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {facts.map((fact) => (
            <div key={fact.label} style={factPill(fact.state)}>
              <span>{fact.label}</span>
              <b>{fact.value}</b>
            </div>
          ))}
        </div>
        <div style={{ ...TYPE.caption, lineHeight: 1.5, color: "var(--accent-text)", fontWeight: 650 }}>
          {copy.next}
        </div>
        {(primaryAction || secondaryAction) && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {primaryAction && (
              <button
                type="button"
                onClick={primaryAction.onClick}
                disabled={primaryAction.disabled}
                data-plan-guide-primary
                style={{ ...guideAction, opacity: primaryAction.disabled ? 0.55 : 1, cursor: primaryAction.disabled ? "not-allowed" : "pointer" }}
              >
                {primaryAction.label}
              </button>
            )}
            {secondaryAction && (
              <button
                type="button"
                onClick={secondaryAction.onClick}
                disabled={secondaryAction.disabled}
                style={{ ...guideActionSecondary, opacity: secondaryAction.disabled ? 0.55 : 1, cursor: secondaryAction.disabled ? "not-allowed" : "pointer" }}
              >
                {secondaryAction.label}
              </button>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

function workspaceInsightPill(tone: WorkspaceRead["insights"][number]["tone"]): React.CSSProperties {
  const color =
    tone === "good" ? "var(--tone-good)"
      : tone === "warn" ? "var(--tone-warn)"
        : tone === "bad" ? "var(--tone-bad)"
          : tone === "focus" ? "var(--accent-text)"
            : "var(--text-2)";
  const background =
    tone === "good" ? "var(--tone-good-bg-1)"
      : tone === "warn" ? "var(--tone-warn-bg)"
        : tone === "bad" ? "var(--tone-bad-bg)"
          : tone === "focus" ? "var(--accent-bg, rgba(26,143,212,0.12))"
            : "var(--card)";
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

function factPill(state?: GuideFact["state"]): React.CSSProperties {
  const color =
    state === "done" ? "var(--tone-good)"
      : state === "needed" ? "var(--tone-warn)"
        : state === "issue" ? "var(--tone-bad)"
          : state === "active" ? "var(--accent-text)"
            : "var(--text-2)";
  const background =
    state === "done" ? "var(--tone-good-bg-1)"
      : state === "needed" ? "var(--tone-warn-bg)"
        : state === "issue" ? "var(--tone-bad-bg)"
          : state === "active" ? "var(--accent-bg, rgba(26,143,212,0.12))"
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

const guideAction: React.CSSProperties = {
  appearance: "none",
  border: "1px solid var(--accent-border, rgba(26,143,212,0.32))",
  background: "var(--accent-bg, rgba(26,143,212,0.12))",
  color: "var(--accent-text)",
  borderRadius: 999,
  padding: "7px 12px",
  fontSize: "0.76rem",
  fontWeight: 740,
};

const guideActionSecondary: React.CSSProperties = {
  ...guideAction,
  borderColor: "var(--border)",
  background: "transparent",
  color: "var(--text-2)",
};
