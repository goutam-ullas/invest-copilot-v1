"use client";

import React from "react";
import type { TransitionPath, TransitionPlan } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { StageKey } from "./StageRail";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";
import type { RouteChoice } from "./PathStage";
import { money, pct } from "./shared";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { ArrowRight } from "lucide-react";

function nextStep(stage: StageKey, hasTarget: boolean, routeChoice: RouteChoice | null, hasRecord: boolean, portfolioScope: boolean): string {
  if (hasRecord) return "Dawo has enough context to monitor this decision and bring it back when a condition changes.";
  if (stage === "lab" && !hasTarget && portfolioScope) return "Review the combined exposure, then shape the portfolio mix you intend Dawo to price.";
  if (stage === "lab" && !hasTarget) return "Review what the portfolio and research say, then decide the position size you intend to hold.";
  if (stage === "target") return "Confirm exactly what should change before comparing execution routes.";
  if (stage === "path" && !routeChoice) return "Choose the tax and exposure trade-off you are willing to accept.";
  if (stage === "tracking") return "Write the reason and at least one condition that should reopen the decision.";
  return "Review the route, then record why this decision should continue to hold.";
}

function BriefFact({ label, value, detail }: { label: string; value: string; detail?: string | null }) {
  return (
    <div style={{ display: "grid", gap: 3, minWidth: 0 }}>
      <div style={{ ...TYPE.microLabel, fontSize: "0.6rem" }}>{label}</div>
      <div style={{ ...TYPE.body, color: "var(--text)", fontWeight: 680, fontVariantNumeric: "tabular-nums", overflowWrap: "anywhere" }}>{value}</div>
      {detail ? <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.45 }}>{detail}</div> : null}
    </div>
  );
}

export function DecisionBrief({
  plan,
  impact,
  route,
  routeChoice,
  stage,
  hasRecord,
  candidate = null,
  hasTargetOverride,
  onChooseTarget,
}: {
  plan: TransitionPlan;
  impact: PlanDecisionImpact;
  route: TransitionPath | null;
  routeChoice: RouteChoice | null;
  stage: StageKey;
  hasRecord: boolean;
  candidate?: WorkspaceDecisionCandidate | null;
  hasTargetOverride?: boolean;
  onChooseTarget?: () => void;
}) {
  const symbol = impact.symbol;
  const portfolioScope = candidate?.type === "theme_cluster" || candidate?.type === "risk_driver" || candidate?.type === "whole_mix";
  const positionTarget = symbol ? plan.target?.position_targets?.[symbol] : null;
  const hasTarget = hasTargetOverride ?? (impact.targetSelected || positionTarget != null || Boolean(plan.target?.weights));
  const moved = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const targetWeight = impact.targetWeight ?? positionTarget ?? impact.currentWeight;
  const scope = portfolioScope && candidate
    ? candidate.title
    : positionTarget != null || (symbol && impact.targetSelected)
    ? `${symbol} position`
    : plan.target?.weights
      ? "Whole portfolio"
      : "Choose a position or portfolio mix";
  const capital = added
    ? `${money(impact.dollarsAdded, impact.currency)} added`
    : moved
      ? `${money(impact.dollarsReduced, impact.currency)} moved`
      : "No capital moved";
  const cost = impact.taxPoint
    ? money(impact.taxPoint.total_cost, impact.currency)
    : moved
      ? "Tax lots incomplete"
      : "No sale cost";
  const clusterDrawdown = portfolioScope && candidate?.weightPct != null
    ? -(candidate.weightPct / 100) * 0.3
    : null;
  const risk = clusterDrawdown != null
    ? `${pct(clusterDrawdown, 1)} estimated portfolio impact`
    : impact.drawdownBefore != null && impact.drawdownAfter != null
    ? `${pct(impact.drawdownBefore, 1)} to ${pct(impact.drawdownAfter, 1)}`
    : "Not measured yet";
  const routeText = routeChoice
    ? `${routeChoice.label}${routeChoice.totalCost != null ? ` · ${money(routeChoice.totalCost, impact.currency)}` : ""}`
    : route?.already_at_target
      ? "No trade required"
      : route?.routes?.length
        ? `${route.routes?.length ?? 0} routes ready`
        : "Not priced yet";
  const status = hasRecord
    ? "Watching"
    : routeChoice || route?.already_at_target
      ? "Ready to record"
      : impact.targetSelected
        ? "Draft target"
        : hasTarget
          ? "In progress"
          : "Needs a target";
  const scopeDetail = portfolioScope
    ? "Applies to the combined exposure, not a single ticker"
    : scope === "Whole portfolio"
      ? "Applies through the target mix or recorded decision"
      : scope === "Choose a position or portfolio mix"
        ? "Start with the holding or mix whose outcome matters most"
        : "Other holdings are not given this target";
  const facts = {
    scope: {
      label: "Decision",
      value: scope,
      detail: scopeDetail,
    },
    capital: { label: "Capital affected", value: capital, detail: impact.dollarsKept != null && symbol ? `${money(impact.dollarsKept, impact.currency)} remains in ${symbol}` : null },
    cost: portfolioScope && !hasTarget
      ? {
          label: "Tax and trading cost",
          value: "Priced after target",
          detail: "Choose the target mix first. Dawo then compares tax and execution routes for the change.",
        }
      : { label: "Estimated cost", value: cost, detail: impact.taxCoverage != null ? `${pct(impact.taxCoverage, 0)} of lots mapped` : null },
    risk: {
      label: portfolioScope ? "Combined drawdown impact" : "Position drawdown impact",
      value: risk,
      detail: portfolioScope ? "If the combined exposure fell 30%" : "If the selected company fell 30%",
    },
    research: portfolioScope && candidate
      ? {
          label: "Evidence path",
          value: `${candidate.symbols.length} held name${candidate.symbols.length === 1 ? "" : "s"} to inspect`,
          detail: "Use the held-name reads to decide which parts of the combined exposure still deserve capital.",
        }
      : { label: "Research read", value: impact.evidence.label, detail: impact.evidence.driverLabel ?? impact.evidence.detail },
    destination: { label: "Destination", value: impact.replacement.label, detail: impact.replacement.read },
    route: { label: "Route", value: routeText, detail: routeChoice?.exposureNote ?? null },
    watch: { label: "Watch record", value: hasRecord ? "Saved" : "Not saved yet", detail: hasRecord ? "Reason and revisit conditions are on file" : "Save the reason and what would change it" },
  };
  const visibleFacts = stage === "lab"
    ? [facts.scope, facts.risk, facts.research, facts.cost]
    : stage === "target"
      ? [facts.scope, facts.capital, facts.risk, facts.destination]
      : stage === "path"
        ? [facts.capital, facts.cost, facts.route, facts.destination]
        : [facts.scope, facts.route, facts.watch, facts.research];

  return (
    <section aria-label="Live decision brief" style={{ borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)", padding: "18px 2px", display: "grid", gap: SPACE.md }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 16, flexWrap: "wrap" }}>
        <div style={{ display: "grid", gap: 5, maxWidth: "72ch" }}>
          <div style={TYPE.microLabel}>Live decision brief</div>
          <h2 style={{ margin: 0, color: "var(--text)", fontSize: "1.08rem", lineHeight: 1.35, letterSpacing: 0 }}>
            {portfolioScope && candidate
              ? `${candidate.title} across ${candidate.symbols.slice(0, 4).join(", ") || "the portfolio"}.`
              : symbol && impact.currentWeight != null
              ? `${symbol}: ${pct(impact.currentWeight, 1)} today${targetWeight != null ? `, ${pct(targetWeight, 1)} after this decision` : ""}.`
              : "Define the portfolio change Dawo should price and watch."}
          </h2>
          <p style={{ ...TYPE.caption, margin: 0, color: "var(--text-2)", lineHeight: 1.55 }}>{nextStep(stage, hasTarget, routeChoice, hasRecord, portfolioScope)}</p>
        </div>
        <span style={{ ...TYPE.caption, color: hasRecord ? "var(--tone-good)" : "var(--accent-text)", fontWeight: 750, border: "1px solid var(--border)", borderRadius: 999, padding: "5px 9px", whiteSpace: "nowrap" }}>{status}</span>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(145px, 1fr))", gap: "14px 20px" }}>
        {visibleFacts.map((fact) => <BriefFact key={fact.label} {...fact} />)}
      </div>

      {portfolioScope && stage === "lab" && !hasTarget && onChooseTarget ? (
        <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 14, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 14, flexWrap: "wrap" }}>
          <div style={{ display: "grid", gap: 3 }}>
            <div style={{ ...TYPE.body, color: "var(--text)", fontWeight: 700 }}>Next: choose the target mix</div>
            <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.45 }}>Tax and route comparisons come immediately after Dawo knows what should change.</div>
          </div>
          <button
            type="button"
            onClick={onChooseTarget}
            style={{ minHeight: 36, padding: "8px 12px", border: "1px solid var(--accent)", borderRadius: 7, background: "var(--accent)", color: "#fff", font: "inherit", fontSize: "0.78rem", fontWeight: 750, cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 7 }}
          >
            Shape target mix
            <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {impact.dataGaps.length > 0 ? (
        <div style={{ ...TYPE.caption, color: "var(--tone-warn)", lineHeight: 1.5 }}>
          Still unresolved: {impact.dataGaps.join(", ")}.
        </div>
      ) : null}
    </section>
  );
}
