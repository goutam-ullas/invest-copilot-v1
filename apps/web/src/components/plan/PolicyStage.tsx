"use client";

/**
 * Stage two: the investment policy statement.
 *
 * The rebalancing path expires — it is this quarter's execution against
 * today's lots at today's prices. The policy does not: what you hold, why,
 * what would take you out of it, and how you rebalance when it drifts. It is
 * the document worth re-reading in two years, or handing to someone who has
 * to decide on your behalf.
 *
 * Every field is authored by the user. The lab supplied evidence and checked
 * arithmetic; nothing here proposes a mix, a band or a cadence. That is why a
 * policy statement is the right final artifact for this product — one written
 * *by* an adviser *for* a client is advice, and one a person writes for
 * themselves with the numbers checked is a record.
 *
 * Versions are kept rather than overwritten, so a policy that changed in March
 * and again in September shows both.
 */

import React from "react";
import { Plus, X } from "lucide-react";
import {
  commitIps,
  getIps,
  getPositionSeed,
  setTransitionTarget,
  type IpsVersion,
  type PositionSeed,
  type TransitionPath,
  type TransitionPlan,
  type TrueConcentration,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import type { TaxCostSignal } from "./PlanAdaptiveGuide";
import type { RouteChoice } from "./PathStage";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { PolicyDocument } from "./PolicyDocument";
import { Card, Caveat, ErrorNote, SectionHeading, money, pct } from "./shared";
import { primaryButton } from "./shared";
import { trackEvent } from "@/providers/PostHogProvider";
import {
  inferConditionPurpose,
  type DecisionConditionPurpose,
  type DecisionWatchCondition,
} from "@/lib/decisionWatch";

const CADENCES: [string, string][] = [
  ["quarterly", "Every quarter"],
  ["semiannual", "Twice a year"],
  ["annual", "Once a year"],
  ["on_drift_only", "Only when it drifts"],
];

const REVISIT_SUGGESTIONS = [
  "My income stops depending on the same companies my savings do.",
  "I need this money sooner than I planned.",
  "The reason I wrote above stops being true.",
  "A holding grows past a share I am comfortable with.",
];

const ROUTE_INPUT_RATIONALE = "Target selected for route pricing.";

function decisionStatementFor(
  impact: PlanDecisionImpact | null | undefined,
  concentration: TrueConcentration | null | undefined,
  nameLimit: number | null,
  candidate?: WorkspaceDecisionCandidate | null,
  clusterTargetWeight?: number | null,
): string {
  if (candidate?.targetKind === "cluster" && clusterTargetWeight != null) {
    const label = candidate.title.split("·")[0]?.trim() || "the selected cluster";
    return `I will hold ${label} across ${candidate.symbols.join(", ")} at no more than ${pct(clusterTargetWeight, 1)} of this portfolio.`;
  }
  const symbol = impact?.symbol ?? concentration?.symbol ?? null;
  if (symbol && impact?.targetWeight != null) {
    const current = impact.currentWeight;
    if (current != null && impact.targetWeight > current + 0.0005) {
      return `I will build ${symbol} toward ${pct(impact.targetWeight, 1)} of this portfolio, subject to the evidence and funding source in this record.`;
    }
    if (current != null && impact.targetWeight < current - 0.0005) {
      return `I will hold ${symbol} at no more than ${pct(impact.targetWeight, 1)} of this portfolio.`;
    }
    return `I will keep ${symbol} near ${pct(impact.targetWeight, 1)} of this portfolio while the recorded evidence still holds.`;
  }
  if (nameLimit != null) return `I will hold no single company above ${nameLimit}% of this portfolio.`;
  return "I will hold the target mix recorded below and revisit it only when one of my saved conditions changes.";
}

function dateAfterDays(days: number): string {
  const date = new Date();
  date.setUTCDate(date.getUTCDate() + Math.max(0, Math.round(days)));
  return date.toISOString().slice(0, 10);
}

function reviewDateForCadence(cadence: string): string | null {
  const days = cadence === "quarterly" ? 91 : cadence === "semiannual" ? 182 : cadence === "annual" ? 365 : null;
  return days == null ? null : dateAfterDays(days);
}

export function PolicyStage({
  plan,
  pendingMix,
  mode = "final",
  onSaved,
  onNext,
  onBuild,
  onPolicySaved,
  concentration,
  taxCost,
  route,
  routeChoice,
  decisionImpact,
  decisionCandidate,
  decisionTargetWeight,
}: {
  plan: TransitionPlan;
  pendingMix?: { weights: Record<string, number>; label?: string } | null;
  mode?: "target" | "final";
  onSaved: (plan: TransitionPlan) => void;
  onNext?: () => void;
  onBuild?: () => void;
  onPolicySaved?: () => void;
  concentration?: TrueConcentration | null;
  taxCost?: TaxCostSignal | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  decisionImpact?: PlanDecisionImpact | null;
  decisionCandidate?: WorkspaceDecisionCandidate | null;
  decisionTargetWeight?: number | null;
}) {
  const [rationale, setRationale] = React.useState(
    plan.rationale?.trim() === ROUTE_INPUT_RATIONALE ? "" : plan.rationale ?? "",
  );
  const [drift, setDrift] = React.useState(5);
  // No single company above this share of the portfolio (register item 34).
  // The headline's "make this my limit" writes the pending value; the policy
  // on record wins once it loads.
  const [nameLimit, setNameLimit] = React.useState<number | null>(() => {
    try { const v = sessionStorage.getItem("dawo_pending_name_limit"); return v ? Number(v) : null; } catch { return null; }
  });
  const [cadence, setCadence] = React.useState("annual");
  const [revisit, setRevisit] = React.useState<string[]>([]);
  const [draftLine, setDraftLine] = React.useState("");
  const [draftPurpose, setDraftPurpose] = React.useState<DecisionConditionPurpose>("reconsider");
  const [conditionPurposes, setConditionPurposes] = React.useState<Record<string, DecisionConditionPurpose>>({});
  const [personalNote, setPersonalNote] = React.useState("");
  const [ips, setIps] = React.useState<{ current: IpsVersion; history: IpsVersion[]; note: string } | null>(null);
  const [currentMix, setCurrentMix] = React.useState<PositionSeed | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<any>(null);
  const formRevisionRef = React.useRef(0);
  const markDraftEdited = React.useCallback(() => {
    formRevisionRef.current += 1;
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    const requestedAtRevision = formRevisionRef.current;
    getIps(plan.id, { decisionKey: decisionCandidate?.id ?? null })
      .then((res) => {
        if (cancelled) return;
        if (!res) setIps(null);
        else setIps(res);
        // The saved record can arrive after the user has started writing. Keep
        // that metadata, but never replace an in-progress draft with it.
        if (formRevisionRef.current !== requestedAtRevision) return;
        if (!res) {
          setRationale(plan.rationale?.trim() === ROUTE_INPUT_RATIONALE ? "" : plan.rationale ?? "");
          setDrift(5);
          setCadence("annual");
          setRevisit([]);
          setConditionPurposes({});
          setPersonalNote("");
          return;
        }
        setRationale(res.current.rationale?.trim() === ROUTE_INPUT_RATIONALE ? "" : res.current.rationale);
        setDrift(res.current.drift_band_pct ?? 5);
        if (res.current.single_name_limit_pct != null) setNameLimit(Number(res.current.single_name_limit_pct));
        setCadence(res.current.review_cadence);
        setRevisit(res.current.revisit ?? []);
        const savedConditions = Array.isArray(res.current.evidence?.watch_conditions)
          ? res.current.evidence.watch_conditions as DecisionWatchCondition[]
          : [];
        setConditionPurposes(Object.fromEntries(savedConditions
          .filter((condition) => condition.kind === "authored" && condition.condition)
          .map((condition) => [condition.condition, condition.purpose])));
        setPersonalNote(String(res.current.evidence?.decision_record?.personal_note ?? ""));
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [decisionCandidate?.id, plan.id, plan.rationale]);

  React.useEffect(() => {
    if (mode !== "target" || nameLimit == null || plan.target?.weights) return;
    let cancelled = false;
    getPositionSeed(plan.account_id)
      .then((seed) => {
        if (!cancelled && seed?.ok) setCurrentMix(seed);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [mode, nameLimit, plan.account_id, plan.target?.weights]);

  const target = plan.target;
  const preservesCurrentMix = Boolean(target?.name?.startsWith("Current portfolio mix (preserved)"));
  const hasTarget = Boolean(target?.weights || pendingMix?.weights);
  const tooShort = rationale.trim().length < 12 || rationale.trim() === ROUTE_INPUT_RATIONALE;
  const needsRevisit = revisit.length === 0;
  const needsRouteChoice = mode === "final" && hasTarget && !routeChoice && route?.already_at_target !== true;
  const cannotRecord = tooShort || needsRevisit || needsRouteChoice || saving;
  const weights = pendingMix?.weights ?? target?.weights ?? {};
  const hasDecisionRecord = Boolean(
    ips?.current?.revisit?.length &&
    ips.current.rationale.trim() !== ROUTE_INPUT_RATIONALE
  );

  const targetPayload = React.useCallback(() => {
    if (pendingMix?.weights) {
      const positionTargets = decisionImpact?.symbol && decisionImpact.targetSelected && decisionImpact.targetWeight != null
        ? { [decisionImpact.symbol]: decisionImpact.targetWeight }
        : undefined;
      return {
        weights: pendingMix.weights,
        position_targets: positionTargets,
        label: pendingMix.label ?? "My mix",
      };
    }
    if (target?.risk_point) return { risk_point: target.risk_point, position_targets: target.position_targets };
    if (target?.weights) return { weights: target.weights, position_targets: target.position_targets, label: target.name ?? "My mix" };
    return null;
  }, [decisionImpact?.symbol, decisionImpact?.targetSelected, decisionImpact?.targetWeight, pendingMix?.label, pendingMix?.weights, target?.name, target?.position_targets, target?.risk_point, target?.weights]);

  const routeInputRationale = React.useCallback(() => (
    rationale.trim() || plan.rationale?.trim() || ROUTE_INPUT_RATIONALE
  ), [plan.rationale, rationale]);

  const savedClusterTarget = decisionCandidate?.targetKind === "cluster"
    ? decisionCandidate.symbols.reduce((sum, symbol) => sum + Number(target?.position_targets?.[symbol] ?? 0), 0)
    : null;
  const pricedClusterTargetWeight = decisionTargetWeight ?? (savedClusterTarget && savedClusterTarget > 0 ? savedClusterTarget : null);
  const clusterTargetWeight = routeChoice?.kind === "hold" && decisionCandidate?.weightPct != null
    ? decisionCandidate.weightPct / 100
    : pricedClusterTargetWeight;
  const isClusterDecision = decisionCandidate?.targetKind === "cluster";
  const decisionStatement = decisionStatementFor(decisionImpact, concentration, nameLimit, decisionCandidate, clusterTargetWeight);
  const watchConditions: DecisionWatchCondition[] = [];
  const watchSymbol = decisionImpact?.symbol ?? concentration?.symbol ?? null;
  if (decisionCandidate?.targetKind === "cluster" && clusterTargetWeight != null) {
    const label = decisionCandidate.title.split("·")[0]?.trim() || "Selected cluster";
    watchConditions.push({
      id: `cluster:${decisionCandidate.id}`,
      kind: "cluster_max",
      purpose: "trim",
      label: `${label} combined size`,
      condition: `${label} across ${decisionCandidate.symbols.join(", ")} exceeds the recorded ${pct(clusterTargetWeight, 1)} maximum.`,
      symbols: decisionCandidate.symbols,
      baseline: decisionCandidate.weightPct != null ? decisionCandidate.weightPct / 100 : null,
      threshold: clusterTargetWeight,
      source: decisionCandidate.relationship?.basis === "correlation" ? "Portfolio correlation map and saved cluster target" : "Portfolio classification map and saved cluster target",
    });
  }
  if (watchSymbol && decisionImpact?.targetWeight != null) {
    watchConditions.push({
      id: `position:${watchSymbol}`,
      kind: "position_max",
      purpose: "trim",
      label: `${watchSymbol} position size`,
      condition: `${watchSymbol} exceeds the recorded ${pct(decisionImpact.targetWeight, 1)} maximum.`,
      symbol: watchSymbol,
      threshold: decisionImpact.targetWeight,
      baseline: decisionImpact.currentWeight,
      source: "Current portfolio and saved target",
    });
  }
  if (watchSymbol && decisionImpact?.evidence.driverId && decisionImpact.evidence.driverLabel) {
    watchConditions.push({
      id: `driver:${watchSymbol}:${decisionImpact.evidence.driverId}`,
      kind: "driver_bar",
      purpose: decisionImpact.evidence.state === "below" ? "increase" : "trim",
      label: `${decisionImpact.evidence.driverLabel} versus the price-needed bar`,
      condition: `${decisionImpact.evidence.driverLabel} crosses the level the current price requires.`,
      symbol: watchSymbol,
      driver_id: decisionImpact.evidence.driverId,
      driver_label: decisionImpact.evidence.driverLabel,
      saved_bar: decisionImpact.evidence.priceNeeds,
      saved_print: decisionImpact.evidence.lastPrint,
      saved_state: decisionImpact.evidence.state,
      source: "Decision-specific company read",
    });
  }
  if (decisionImpact?.hidden.themeLabel && decisionImpact.hidden.themeWeight != null && decisionImpact.hidden.themeTopHoldings.length > 0) {
    watchConditions.push({
      id: `cluster:${decisionImpact.hidden.themeLabel}`,
      kind: "cluster_max",
      purpose: "reconsider",
      label: `${decisionImpact.hidden.themeLabel} exposure`,
      condition: `${decisionImpact.hidden.themeLabel} exposure re-expands through this or a correlated holding.`,
      symbol: watchSymbol,
      symbols: decisionImpact.hidden.themeTopHoldings,
      baseline: decisionImpact.hidden.themeWeight,
      threshold: Math.min(1, decisionImpact.hidden.themeWeight + 0.03),
      source: "Portfolio exposure map",
    });
  }
  (route?.lots_approaching_long_term ?? []).slice(0, 3).forEach((lot) => {
    watchConditions.push({
      id: `tax:${lot.symbol}:${lot.lot_id}`,
      kind: "tax_date",
      purpose: "reconsider",
      label: `${lot.symbol} lower-tax date`,
      condition: `${lot.symbol} lot ${lot.lot_id} reaches its lower-tax date.`,
      symbol: lot.symbol,
      due_on: dateAfterDays(lot.days_to_long_term),
      source: "Saved tax-lot route",
    });
  });
  const scheduledReview = reviewDateForCadence(cadence);
  if (scheduledReview) {
    watchConditions.push({
      id: `review:${plan.id}:${cadence}`,
      kind: "review_date",
      purpose: "reconsider",
      label: "Scheduled decision review",
      condition: `Review the saved reason, target, evidence, and route on the ${cadence} cadence even if no threshold changes.`,
      due_on: scheduledReview,
      source: "Saved review cadence",
    });
  }
  revisit.forEach((condition, index) => {
    watchConditions.push({
      id: `authored:${index}`,
      kind: "authored",
      purpose: conditionPurposes[condition] ?? inferConditionPurpose(condition),
      label: "Your written condition",
      condition,
      symbol: watchSymbol,
      source: "Decision record",
    });
  });

  const decisionEvidence = React.useCallback(() => {
    const capturedAt = new Date().toISOString();
    const evidence: Record<string, any> = {
      source: "plan_page",
      captured_at: capturedAt,
      decision_scope: decisionCandidate ? {
        candidate_id: decisionCandidate.id,
        candidate_type: decisionCandidate.type,
        target_kind: decisionCandidate.targetKind,
        title: decisionCandidate.title,
        symbols: decisionCandidate.symbols,
        current_weight: decisionCandidate.weightPct != null ? decisionCandidate.weightPct / 100 : null,
        target_weight: decisionCandidate.targetKind === "cluster" ? clusterTargetWeight : decisionImpact?.targetWeight ?? null,
        relationship: decisionCandidate.relationship ?? null,
      } : null,
    };
    if (decisionImpact) {
      evidence.live_decision_impact = {
        symbol: decisionImpact.symbol,
        currency: decisionImpact.currency,
        current_weight: decisionImpact.currentWeight,
        target_weight: decisionImpact.targetWeight,
        change_weight: decisionImpact.changeWeight,
        moved_weight: decisionImpact.movedWeight,
        add_weight: decisionImpact.addWeight,
        dollars_kept: decisionImpact.dollarsKept,
        dollars_reduced: decisionImpact.dollarsReduced,
        dollars_added: decisionImpact.dollarsAdded,
        tax_cost_at_target: decisionImpact.taxPoint?.total_cost ?? null,
        tax_sell_value: decisionImpact.taxPoint?.sell_value ?? null,
        replacement_mode: decisionImpact.replacement.mode,
        replacement_read: decisionImpact.replacement.read,
        replacement_scenario: decisionImpact.replacement.scenario ? {
          after_theme_weight: decisionImpact.replacement.scenario.afterThemeWeight,
          after_correlated_weight: decisionImpact.replacement.scenario.afterCorrelatedWeight,
          after_cash_weight: decisionImpact.replacement.scenario.afterCashWeight,
          avoid: decisionImpact.replacement.scenario.avoid,
          candidate_symbols: decisionImpact.replacement.scenario.candidates.map((candidate) => candidate.symbol),
          evidence_backed_dollars: decisionImpact.replacement.scenario.evidenceBackedDollars,
        } : null,
        research_support: decisionImpact.evidence.label,
        research_detail: decisionImpact.evidence.detail,
        research_driver_id: decisionImpact.evidence.driverId ?? null,
        research_driver: decisionImpact.evidence.driverLabel ?? null,
        research_price_needs: decisionImpact.evidence.priceNeeds ?? null,
        research_trend: decisionImpact.evidence.trend ?? null,
        research_last_print: decisionImpact.evidence.lastPrint ?? null,
        research_state: decisionImpact.evidence.state ?? null,
        hidden_theme: decisionImpact.hidden.themeLabel,
        hidden_theme_weight: decisionImpact.hidden.themeWeight,
        hidden_theme_holdings: decisionImpact.hidden.themeTopHoldings,
        correlated_weight: decisionImpact.hidden.correlatedWeight,
        data_gaps: decisionImpact.dataGaps,
      };
    }
    if (routeChoice) {
      evidence.accepted_route = routeChoice;
    }
    if (route) {
      const priced = route.routes
        .map((candidate) => candidate.total_cost_of_route ?? candidate.total_estimated_tax)
        .filter((n): n is number => typeof n === "number" && Number.isFinite(n));
      evidence.route_context = {
        route_count: route.routes?.length ?? 0,
        already_at_target: route.already_at_target,
        lowest_cost: priced.length ? Math.min(...priced) : null,
        highest_cost: priced.length ? Math.max(...priced) : null,
        lots_approaching_long_term: route.lots_approaching_long_term?.length ?? 0,
        wash_sale_applies: Boolean(route.wash_sales?.applies),
        cross_border_rules: route.cross_border_flags?.filter((flag) => flag.applied !== false).length ?? 0,
        excluded_currency_lots: route.currency?.excluded_lots?.length ?? 0,
      };
    }
    if (concentration?.ok && concentration.symbol) {
      evidence.concentration = {
        symbol: concentration.symbol,
        combined_weight: concentration.combined_weight ?? concentration.broker_weight ?? null,
        notable: concentration.notable,
      };
    }
    const alternatives = [
      {
        id: "hold",
        label: "Hold at the current size",
        selected: Boolean(route?.already_at_target),
        estimated_tax: 0,
        total_cost: 0,
        consequence: decisionImpact?.currentWeight != null
          ? `Keep ${pct(decisionImpact.currentWeight, 1)} in ${decisionImpact.symbol ?? "the focused holding"} and retain the current concentration risk.`
          : "Keep the current portfolio and its existing exposure.",
      },
      ...(route?.routes ?? []).map((candidate) => ({
        id: `route:${candidate.years}`,
        label: candidate.label,
        selected: routeChoice?.years === candidate.years,
        estimated_tax: candidate.total_estimated_tax,
        total_cost: candidate.total_cost_of_route,
        consequence: candidate.exposure_note,
      })),
    ];
    const evidenceUsed = [
      decisionCandidate?.targetKind === "cluster" ? {
        label: `${decisionCandidate.title.split("·")[0]?.trim() || "Cluster"} scope`,
        detail: `${decisionCandidate.symbols.join(", ")} move from ${pct(decisionCandidate.weightPct != null ? decisionCandidate.weightPct / 100 : null, 1)} combined to a ${pct(clusterTargetWeight, 1)} recorded maximum. ${decisionCandidate.relationship?.interpretation ?? "Review the relationship evidence before acting."}`,
        source: decisionCandidate.relationship?.basis === "correlation" ? "Portfolio correlation map" : "Portfolio classification and correlation map",
      } : null,
      decisionImpact ? {
        label: "Portfolio size and downside",
        detail: `${decisionImpact.symbol ?? "The focused holding"} moves from ${pct(decisionImpact.currentWeight, 1)} to ${pct(decisionImpact.targetWeight, 1)}; a 30% name drawdown changes from ${pct(Math.abs(decisionImpact.drawdownBefore ?? 0), 1)} to ${pct(Math.abs(decisionImpact.drawdownAfter ?? 0), 1)} of the portfolio.`,
        source: "Current portfolio and target",
      } : null,
      decisionImpact ? {
        label: decisionImpact.evidence.label,
        detail: decisionImpact.evidence.driverLabel
          ? decisionImpact.evidence.priceNeedsStatus === "outside_model_range"
            ? `${decisionImpact.evidence.driverLabel}: the single-driver solve is outside the model's useful range; latest ${pct(decisionImpact.evidence.lastPrint, 1)} and trend ${pct(decisionImpact.evidence.trend, 1)} remain context, not a required hurdle.`
            : `${decisionImpact.evidence.driverLabel}: latest ${pct(decisionImpact.evidence.lastPrint, 1)}, trend ${pct(decisionImpact.evidence.trend, 1)}, price needs ${pct(decisionImpact.evidence.priceNeeds, 1)}.`
          : decisionImpact.evidence.detail,
        source: "Decision-specific company read",
      } : null,
      routeChoice ? {
        label: "Accepted route",
        detail: `${routeChoice.label}${routeChoice.totalCost != null ? ` with ${money(routeChoice.totalCost, plan.base_currency)} estimated explicit cost` : ""}.`,
        source: "Tax-lot route comparison",
      } : null,
      decisionImpact?.hidden.themeLabel && decisionImpact.hidden.themeWeight != null ? {
        label: "Related exposure",
        detail: `${pct(decisionImpact.hidden.themeWeight, 1)} remains tied to ${decisionImpact.hidden.themeLabel}.`,
        source: "Portfolio exposure map",
      } : null,
    ].filter(Boolean);
    evidence.decision_record = {
      statement: decisionStatement,
      decided_at: capturedAt,
      personal_note: personalNote.trim() || null,
      estimated_tax_cost: routeChoice?.estimatedTax ?? decisionImpact?.taxPoint?.estimated_tax ?? null,
      evidence_used: evidenceUsed,
      alternatives_considered: alternatives,
    };
    evidence.watch_conditions = watchConditions;
    return evidence;
  }, [clusterTargetWeight, concentration, decisionCandidate, decisionImpact, decisionStatement, personalNote, plan.base_currency, route, routeChoice, watchConditions]);

  const dynamicRevisitSuggestions = React.useMemo(() => {
    const lines: string[] = [];
    if (decisionCandidate?.targetKind === "cluster" && clusterTargetWeight != null) {
      lines.push(`${decisionCandidate.title.split("·")[0]?.trim() || "The cluster"} rises above ${pct(Math.min(1, clusterTargetWeight + 0.03), 0)} of the portfolio.`);
    }
    const symbol = concentration?.symbol ?? decisionImpact?.symbol ?? "the largest holding";
    const limit = nameLimit ?? (decisionImpact?.targetWeight != null ? Math.round(decisionImpact.targetWeight * 100) : null);
    if (limit != null) {
      lines.push(`${symbol} rises above ${limit + 3}% of the portfolio.`);
    }
    if (decisionImpact?.evidence.driverLabel && decisionImpact.evidence.priceNeedsStatus !== "outside_model_range") {
      lines.push(`${decisionImpact.evidence.driverLabel} prints below the bar Dawo says the price needs.`);
    } else {
      lines.push("The research reason for the remaining size stops being true.");
    }
    if (decisionImpact?.hidden.themeLabel && decisionImpact.hidden.themeWeight != null) {
      lines.push(`${decisionImpact.hidden.themeLabel} exposure climbs above ${pct(decisionImpact.hidden.themeWeight + 0.03, 0)} of the portfolio.`);
    } else if (decisionImpact?.hidden.correlatedWeight != null) {
      lines.push(`Highly correlated exposure climbs above ${pct(decisionImpact.hidden.correlatedWeight + 0.03, 0)} of the portfolio.`);
    }
    if (route?.lots_approaching_long_term?.length) {
      lines.push("The near-term tax lots cross into better treatment.");
    }
    if (taxCost?.status && taxCost.status !== "pass") {
      lines.push("Missing tax lots are added and the route cost changes materially.");
    }
    return lines;
  }, [clusterTargetWeight, concentration?.symbol, decisionCandidate, decisionImpact, nameLimit, route?.lots_approaching_long_term?.length, taxCost?.status]);

  const availableRevisitSuggestions = React.useMemo(
    () => [...dynamicRevisitSuggestions, ...REVISIT_SUGGESTIONS]
      .filter((suggestion, index, all) => all.indexOf(suggestion) === index && !revisit.includes(suggestion)),
    [dynamicRevisitSuggestions, revisit],
  );

  const commitTargetAndPriceRoute = async () => {
    const payload = targetPayload();
    if (!payload) return;
    setSaving(true);
    setError(null);
    try {
      let savedPlan: TransitionPlan | null = null;
      if (pendingMix?.weights) {
        const saved = await setTransitionTarget(plan.id, payload, routeInputRationale());
        savedPlan = saved.plan;
      }
      if (ips || nameLimit != null) {
        setIps(await commitIps(plan.id, {
          rationale: routeInputRationale(),
          drift_band_pct: drift,
          single_name_limit_pct: nameLimit,
          review_cadence: cadence,
          revisit,
          evidence: decisionEvidence(),
        }));
      }
      if (savedPlan) onSaved(savedPlan);
      trackEvent("target_committed", { plan_id: plan.id, scope: pendingMix?.weights ? "whole_mix" : "policy_limit", has_name_limit: nameLimit != null });
      onNext?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const commitCurrentMixLimitAndPriceRoute = async () => {
    if (!currentMix?.ok || nameLimit == null) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await setTransitionTarget(
        plan.id,
        { weights: currentMix.weights, label: "Current mix" },
        routeInputRationale(),
      );
      setIps(await commitIps(plan.id, {
        rationale: routeInputRationale(),
        drift_band_pct: drift,
        single_name_limit_pct: nameLimit,
        review_cadence: cadence,
        revisit,
        evidence: decisionEvidence(),
      }));
      onSaved(saved.plan);
      trackEvent("target_committed", { plan_id: plan.id, scope: "portfolio_limit", has_name_limit: true });
      onNext?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const commit = async () => {
    if (tooShort || needsRevisit) return;
    setSaving(true);
    setError(null);
    try {
      let savedPlan: TransitionPlan | null = null;
      // A mix carried in from the lab becomes the plan's target first —
      // otherwise the statement would describe a mix the plan never recorded.
      const payload = targetPayload();
      if (payload) {
        const saved = await setTransitionTarget(
          plan.id,
          payload,
          rationale.trim(),
        );
        savedPlan = saved.plan;
      }
      setIps(await commitIps(plan.id, {
        rationale: rationale.trim(),
        drift_band_pct: drift,
        single_name_limit_pct: nameLimit,
        review_cadence: cadence,
        revisit,
        evidence: decisionEvidence(),
      }));
      if (savedPlan) onSaved(savedPlan);
      trackEvent("decision_saved", {
        plan_id: plan.id,
        revisit_count: revisit.length,
        cadence,
        has_route: Boolean(routeChoice || route?.already_at_target),
        has_position_target: Boolean(plan.target?.position_targets && Object.keys(plan.target.position_targets).length),
      });
      trackEvent("decision_record_saved", {
        plan_id: plan.id,
        revisit_count: revisit.length,
        cadence,
        has_route: Boolean(routeChoice || route?.already_at_target),
        scope: decisionImpact?.symbol ? "position" : "whole_portfolio",
        symbol: decisionImpact?.symbol ?? null,
      });
      trackEvent("watch_created", { plan_id: plan.id, revisit_count: revisit.length, cadence });
      try { sessionStorage.removeItem("dawo_pending_name_limit"); } catch { /* ignore */ }
      onPolicySaved?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  if (!hasTarget && !pendingMix) {
    return (
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <SectionHeading
          lede={mode === "target"
            ? "Choose the destination before looking at tax. Dawo needs a target to price; the reason and watch rules come after you have seen the route."
            : "Save the decision after there is a target. Any single-company limit you set is kept and carried into this record."}
        />
        <Card>
          <div style={{ display: "grid", gap: SPACE.md, maxWidth: 620 }}>
            <div style={TYPE.microLabel}>No target yet</div>
            <p style={{ ...TYPE.body, color: "var(--text-2)", margin: 0, lineHeight: 1.65 }}>
              {nameLimit != null
                ? `Your ${nameLimit}% single-company limit is saved for this draft. You can keep the current asset mix and price only the concentration limit, or change the whole target in Decide.`
                : "Use Decide to choose the destination first. Then Dawo can price the after-tax route and turn the decision into a record."}
            </p>
            {nameLimit != null && currentMix?.ok && (
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <button
                  type="button"
                  onClick={commitCurrentMixLimitAndPriceRoute}
                  disabled={saving}
                  style={{ ...primaryButton, justifySelf: "start", opacity: saving ? 0.5 : 1, cursor: saving ? "not-allowed" : "pointer" }}
                >
                  {saving ? "Saving target..." : "Keep current mix and price this limit →"}
                </button>
                {!currentMix.reliable && currentMix.note && <Caveat>{currentMix.note}</Caveat>}
              </div>
            )}
            {onBuild && (
              <button type="button" onClick={onBuild} style={{ ...chip, justifySelf: "start", borderStyle: "solid", padding: "7px 13px" }}>
                Build target mix →
              </button>
            )}
          </div>
        </Card>
      </div>
    );
  }

  if (mode === "target") {
    return (
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <SectionHeading
          lede="Confirm what Dawo should price. This saves the target and any single-company limit as route inputs; the final reason and watch rules come after the route."
        />
        <PolicyContextCard mode="target" concentration={concentration} taxCost={taxCost} route={route} currency={plan.base_currency} decisionCandidate={decisionCandidate} />
        {decisionImpact && <DecisionSummaryCard mode="target" impact={decisionImpact} />}

        <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>Target to price</div>
              {target?.position_targets && Object.entries(target.position_targets).map(([symbol, weight]) => (
                <div key={symbol} style={{ display: "flex", justifyContent: "space-between", ...TYPE.body, paddingBottom: 8, borderBottom: "1px solid var(--border-soft)" }}>
                  <strong>{symbol} position target</strong>
                  <strong style={TYPE.numeric}>{pct(weight, 1)}</strong>
                </div>
              ))}
              <div style={{ display: "grid", gap: 5 }}>
                {Object.entries(weights)
                  .sort(([, a], [, b]) => (b as number) - (a as number))
                  .map(([asset, weight]) => (
                    <div key={asset} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>{asset.replace(/_/g, " ")}</span>
                      <span style={TYPE.numeric}>{pct(weight as number, 0)}</span>
                    </div>
                  ))}
              </div>
              {target?.source === "researched_point" && target.name && (
                <Caveat>Taken from the researched point “{target.name}”.</Caveat>
              )}
              {preservesCurrentMix && (
                <Caveat>The asset mix is carried forward from the current portfolio so the named target can be priced. It is not a new allocation choice.</Caveat>
              )}
              {!preservesCurrentMix && (pendingMix || target?.source === "lab_mix") && (
                <Caveat>This is the mix you chose or confirmed; Dawo did not select it.</Caveat>
              )}
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>Concentration limit for pricing</div>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>No single company above</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={1} max={50} step={1} value={nameLimit ?? ""}
                    placeholder="—"
                    onChange={(e) => setNameLimit(e.target.value === "" ? null : Number(e.target.value))}
                    style={numberInput} aria-label="Single-company limit in percent of the portfolio" />
                  <span style={TYPE.caption}>%</span>
                </span>
              </label>
              {nameLimit == null && (
                <button
                  type="button"
                  onClick={() => setNameLimit(10)}
                  style={{ ...chip, justifySelf: "start", borderStyle: "solid" }}
                >
                  Use 10% as a single-company limit
                </button>
              )}
              <div style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5 }}>
                Optional, but useful when the problem is one company rather than the whole asset mix.
                If set, the route prices bringing each name down to it before measuring the asset classes.
              </div>
              <Caveat>
                This is not the final decision record. It is the input needed so the route
                can show the tax and timing consequences.
              </Caveat>
            </div>
          </Card>
        </div>

        {error && <ErrorNote detail={error} />}

        <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" onClick={commitTargetAndPriceRoute} disabled={saving}
            style={{ ...primaryButton, opacity: saving ? 0.5 : 1, cursor: saving ? "not-allowed" : "pointer" }}>
            {saving ? "Saving target…" : "Price the route →"}
          </button>
          {onBuild && (
            <button type="button" onClick={onBuild} style={{ ...chip, borderStyle: "solid", padding: "7px 13px" }}>
              Change target mix
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="decisionRecordPage" style={{ display: "grid", gap: SPACE.xl }}>
      <SectionHeading
        lede={route?.already_at_target
          ? "Record why holding is intentional and what should make you reconsider it."
          : "Write the reason and the conditions that should reopen this decision. Dawo keeps the route and evidence attached."}
      />
      <DecisionRecordPreview
        decisionStatement={decisionStatement}
        decisionImpact={decisionImpact}
        route={route}
        routeChoice={routeChoice}
        revisit={revisit}
        suggestedRevisit={dynamicRevisitSuggestions}
        nameLimit={nameLimit}
        currency={plan.base_currency}
        personalNote={personalNote}
        watchConditions={watchConditions}
        decisionCandidate={decisionCandidate}
        clusterTargetWeight={clusterTargetWeight}
      />

      <details className="decisionRecordEvidenceDisclosure">
        <summary>Review portfolio, route, and evidence attached to this record</summary>
        <div className="decisionRecordEvidenceGrid">
          <PolicyContextCard mode="final" concentration={concentration} taxCost={taxCost} route={route} routeChoice={routeChoice} currency={plan.base_currency} decisionCandidate={decisionCandidate} />
          {decisionImpact && <DecisionSummaryCard mode="final" impact={decisionImpact} />}
        </div>
      </details>

      <div className="decisionRecordEditor">
        <div className="decisionRecordPrimaryColumn">
          <Card className="decisionRecordHoldingsCard">
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div className="decisionRecordCardTitle">{isClusterDecision ? "Named cluster target" : "Target on record"}</div>
              {isClusterDecision ? (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 12, ...TYPE.body }}>
                    <strong>{decisionCandidate?.title.split("·")[0]?.trim() || "Selected cluster"}</strong>
                    <strong style={TYPE.numeric}>{pct(clusterTargetWeight, 1)} combined</strong>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {decisionCandidate?.symbols.map((symbol) => (
                      <span key={symbol} style={{ ...chip, cursor: "default" }}>{symbol}</span>
                    ))}
                  </div>
                  <Caveat>Only these named holdings share this target. The unchanged asset sleeve and unrelated holdings are not part of this decision.</Caveat>
                </>
              ) : (
                <>
                  {target?.position_targets && Object.entries(target.position_targets).length > 0 && (
                    <div className="decisionRecordPositionTargets">
                      {Object.entries(target.position_targets).map(([symbol, weight]) => (
                        <div key={symbol}>
                          <strong>{symbol} position target</strong>
                          <strong style={TYPE.numeric}>{pct(weight, 1)}</strong>
                        </div>
                      ))}
                    </div>
                  )}
                  <div style={{ display: "grid", gap: 5 }}>
                    {target?.position_targets && Object.entries(target.position_targets).length > 0 && (
                      <span style={TYPE.microLabel}>Portfolio mix</span>
                    )}
                    {Object.entries(weights)
                      .sort(([, a], [, b]) => (b as number) - (a as number))
                      .map(([asset, weight]) => (
                        <div key={asset} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                          <span style={{ color: "var(--text-2)" }}>{asset.replace(/_/g, " ")}</span>
                          <span style={TYPE.numeric}>{pct(weight as number, 0)}</span>
                        </div>
                      ))}
                  </div>
                  {target?.source === "researched_point" && target.name && (
                    <Caveat>Taken from the researched point “{target.name}”.</Caveat>
                  )}
                  {preservesCurrentMix && (
                    <Caveat>The asset mix is carried forward from the current portfolio so the named target can be priced. It is not a new allocation choice.</Caveat>
                  )}
                  {!preservesCurrentMix && (pendingMix || target?.source === "lab_mix") && (
                    <Caveat>This is the mix you chose or confirmed; Dawo did not select it.</Caveat>
                  )}
                </>
              )}
            </div>
          </Card>

          <Card className="decisionRecordReasonCard">
            <div style={{ display: "grid", gap: SPACE.sm }}>
              <label htmlFor="policy-why" style={{ display: "grid", gap: 4 }}>
                <span className="decisionRecordCardTitle"><b>1</b> Why this decision</span>
                <span style={{ ...TYPE.caption, maxWidth: "58ch" }}>Write the reason future-you should remember.</span>
              </label>
              <textarea
                id="policy-why"
                aria-label="Decision rationale"
                value={rationale}
                onChange={(e) => {
                  markDraftEdited();
                  setRationale(e.target.value);
                }}
                rows={4}
                placeholder="For example: my salary and most of my savings depend on the same company, and I want that to stop being true by the time I am 45."
                style={{
                  background: "var(--input-bg, var(--card2))", color: "var(--text)",
                  border: "1px solid var(--border)", borderRadius: 8,
                  padding: "12px 14px", fontSize: "var(--fs-app-body, 1rem)", lineHeight: 1.55,
                  resize: "vertical", fontFamily: "inherit",
                }}
              />
              {tooShort && (
                <div style={{ ...TYPE.caption, color: "var(--tone-warn)" }}>
                  Write at least one clear sentence before this becomes a decision record.
                </div>
              )}
            </div>
          </Card>
        </div>

        <div className="decisionRecordRulesColumn">
          <Card className="decisionRecordRulesCard">
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div className="decisionRecordCardTitle">Portfolio rules</div>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>{isClusterDecision ? "When the combined cluster drifts by" : "When any holding drifts by"}</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={0.5} max={25} step={0.5} value={drift}
                    onChange={(e) => {
                      markDraftEdited();
                      setDrift(Number(e.target.value) || 5);
                    }}
                    style={numberInput} aria-label="Drift band in percentage points" />
                  <span style={TYPE.caption}>points</span>
                </span>
              </label>
              {!isClusterDecision && (
                <>
                  <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <span style={{ ...TYPE.body, flex: 1 }}>No single company above</span>
                    <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                      <input type="number" min={1} max={50} step={1} value={nameLimit ?? ""}
                        placeholder="—"
                        onChange={(e) => {
                          markDraftEdited();
                          setNameLimit(e.target.value === "" ? null : Number(e.target.value));
                        }}
                        style={numberInput} aria-label="Single-company limit in percent of the portfolio" />
                      <span style={TYPE.caption}>%</span>
                    </span>
                  </label>
                  {nameLimit == null && (
                    <button
                      type="button"
                      onClick={() => {
                        markDraftEdited();
                        setNameLimit(10);
                      }}
                      style={{ ...chip, justifySelf: "start", borderStyle: "solid" }}
                    >
                      Use 10% as a single-company limit
                    </button>
                  )}
                </>
              )}
              <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
                {isClusterDecision
                  ? `This band applies to the combined ${decisionCandidate?.symbols.join(", ")} target. Individual company limits belong in separate position decisions.`
                  : "Counting unvested grants and what your funds hold of it. Leave it empty and the record is in asset classes only; set it and the path prices bringing each name down to it, lot by lot, before the classes."}
              </div>
              <label style={{ display: "grid", gap: 4 }}>
                <span style={TYPE.body}>And I will look</span>
                <select value={cadence} onChange={(e) => {
                  markDraftEdited();
                  setCadence(e.target.value);
                }}
                  style={selectStyle} aria-label="Review cadence">
                  {CADENCES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
              <Caveat>
                A band is not a rule you must obey — it is the point at which the plan
                you wrote stops being the plan you are holding.
              </Caveat>
            </div>
          </Card>

          <Card className="decisionRecordWatchCard">
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div className="decisionRecordCardTitle"><b>2</b> What should reopen this decision?</div>
              <div style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                Add a concrete evidence, price, date, or life event.
              </div>
              {revisit.map((line, index) => (
                <div key={index} style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                  <span style={{ ...TYPE.caption, color: "var(--accent-text)", border: "1px solid var(--accent-border, var(--border))", borderRadius: 999, padding: "2px 7px", whiteSpace: "nowrap", textTransform: "capitalize" }}>
                    {conditionPurposes[line] ?? inferConditionPurpose(line)}
                  </span>
                  <span style={{ ...TYPE.body, flex: 1 }}>{line}</span>
                  <button type="button"
                    onClick={() => {
                      markDraftEdited();
                      setRevisit((prev) => prev.filter((_, i) => i !== index));
                      setConditionPurposes((prev) => {
                        const next = { ...prev };
                        delete next[line];
                        return next;
                      });
                    }}
                    aria-label={`Remove: ${line}`}
                    title="Remove condition"
                    style={{ appearance: "none", display: "grid", placeItems: "center", width: 32, height: 32, padding: 0, background: "none", border: "none", borderRadius: 6, color: "var(--muted)", cursor: "pointer" }}>
                    <X size={16} aria-hidden="true" />
                  </button>
                </div>
              ))}
              <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) auto auto", gap: 6 }}>
                <input
                  value={draftLine}
                  onChange={(e) => {
                    markDraftEdited();
                    setDraftLine(e.target.value);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && draftLine.trim()) {
                      markDraftEdited();
                      const line = draftLine.trim();
                      setRevisit((prev) => [...prev, line]);
                      setConditionPurposes((prev) => ({ ...prev, [line]: draftPurpose }));
                      setDraftLine("");
                    }
                  }}
                  placeholder="Add a condition"
                  style={{
                    flex: 1, minWidth: 0,
                    background: "var(--input-bg, var(--card2))", color: "var(--text)",
                    border: "1px solid var(--border)", borderRadius: 7,
                    minHeight: 42, padding: "9px 11px", fontSize: "var(--fs-app-small, 0.925rem)",
                    fontFamily: "inherit",
                  }}
                />
                <select
                  aria-label="What this condition could justify"
                  value={draftPurpose}
                  onChange={(event) => {
                    markDraftEdited();
                    setDraftPurpose(event.target.value as DecisionConditionPurpose);
                  }}
                  style={{ ...selectStyle, minWidth: 108 }}
                >
                  <option value="increase">Increase</option>
                  <option value="trim">Trim</option>
                  <option value="reconsider">Reconsider</option>
                </select>
                <button type="button"
                  onClick={() => {
                    if (!draftLine.trim()) return;
                    markDraftEdited();
                    const line = draftLine.trim();
                    setRevisit((prev) => [...prev, line]);
                    setConditionPurposes((prev) => ({ ...prev, [line]: draftPurpose }));
                    setDraftLine("");
                  }}
                  style={{ ...chip, borderStyle: "solid" }}>
                  <Plus size={15} aria-hidden="true" /> Add
                </button>
              </div>
              <div className="decisionRecordSuggestions">
                {availableRevisitSuggestions.slice(0, 3).map((s) => (
                  <button key={s} type="button"
                    onClick={() => {
                      markDraftEdited();
                      setRevisit((prev) => [...prev, s]);
                      setConditionPurposes((prev) => ({ ...prev, [s]: inferConditionPurpose(s) }));
                    }}
                    style={{ ...chip, textAlign: "left", maxWidth: 250 }}>
                    <Plus size={14} aria-hidden="true" /> {s}
                  </button>
                ))}
                {availableRevisitSuggestions.length > 3 && (
                  <details className="decisionRecordSuggestionMore">
                    <summary>More suggestions</summary>
                    <div>
                      {availableRevisitSuggestions.slice(3).map((s) => (
                        <button key={s} type="button"
                          onClick={() => {
                            markDraftEdited();
                            setRevisit((prev) => [...prev, s]);
                            setConditionPurposes((prev) => ({ ...prev, [s]: inferConditionPurpose(s) }));
                          }}
                          style={{ ...chip, textAlign: "left" }}>
                          <Plus size={14} aria-hidden="true" /> {s}
                        </button>
                      ))}
                    </div>
                  </details>
                )}
              </div>
              {needsRevisit && (
                <div style={{ ...TYPE.caption, color: "var(--tone-warn)" }}>
                  Add at least one condition, so the plan has a trigger instead of “nothing recorded.”
                </div>
              )}
            </div>
          </Card>

          <Card className="decisionRecordNoteCard">
            <div style={{ display: "grid", gap: SPACE.sm }}>
              <label htmlFor="decision-personal-note" style={{ display: "grid", gap: 4 }}>
                <span className="decisionRecordCardTitle">Personal note <small>Optional</small></span>
                <span style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                  Context you will want when this decision comes back, without turning it into another rule.
                </span>
              </label>
              <textarea
                id="decision-personal-note"
                aria-label="Optional personal note"
                value={personalNote}
                onChange={(event) => {
                  markDraftEdited();
                  setPersonalNote(event.target.value);
                }}
                rows={3}
                maxLength={1200}
                placeholder="For example: I am comfortable taking a year to complete this because the cash is not needed before 2029."
                style={{
                  background: "var(--input-bg, var(--card2))", color: "var(--text)",
                  border: "1px solid var(--border)", borderRadius: 8,
                  padding: "12px 14px", fontSize: "var(--fs-app-body, 1rem)", lineHeight: 1.55,
                  resize: "vertical", fontFamily: "inherit",
                }}
              />
            </div>
          </Card>
        </div>
      </div>

      {error && <ErrorNote detail={error} />}

      <div className="decisionRecordSaveBar">
        <button type="button" onClick={commit} disabled={cannotRecord}
          style={{ ...primaryButton, opacity: cannotRecord ? 0.5 : 1, cursor: cannotRecord ? "not-allowed" : "pointer" }}>
          {saving ? "Saving…" : hasDecisionRecord ? "Save a new version" : "Save decision"}
        </button>
        <span style={TYPE.caption}>
          {tooShort
            ? "Add your reason to continue."
            : needsRevisit
              ? "Add one condition that would bring you back."
              : hasDecisionRecord
                ? "Saved. Monitor uses these conditions."
                : needsRouteChoice
                  ? "Choose the route you are accepting before saving."
                  : "Ready to save and monitor."}
        </span>
      </div>

      {/* The document, not a receipt. This is the artifact that gets compared
          to what an adviser hands over — which is the comparison the whole
          product wants to be measured on. */}
      {hasDecisionRecord && ips && (
        <PolicyDocument planId={plan.id} current={ips.current} history={ips.history} />
      )}
    </div>
  );
}

const chip: React.CSSProperties = {
  appearance: "none", display: "inline-flex", alignItems: "center", gap: 5, background: "transparent",
  border: "1px solid var(--border)", borderRadius: 7,
  minHeight: 36, padding: "7px 10px", fontSize: "var(--fs-app-small, 0.925rem)", lineHeight: 1.25,
  color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit",
};

const numberInput: React.CSSProperties = {
  width: 72,
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 6,
  minHeight: 40,
  padding: "8px 9px",
  fontSize: "var(--fs-app-body, 1rem)",
  fontVariantNumeric: "tabular-nums",
  textAlign: "right",
};

const selectStyle: React.CSSProperties = {
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 7,
  minHeight: 42,
  padding: "9px 11px",
  fontSize: "var(--fs-app-small, 0.925rem)",
};

function PolicyContextCard({
  mode,
  concentration,
  taxCost,
  route,
  routeChoice,
  currency,
  decisionCandidate,
}: {
  mode: "target" | "final";
  concentration?: TrueConcentration | null;
  taxCost?: TaxCostSignal | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  currency: string;
  decisionCandidate?: WorkspaceDecisionCandidate | null;
}) {
  const facts: { label: string; body: string; tone?: "warn" | "good" | "accent" }[] = [];
  if (concentration?.ok && concentration.symbol) {
    facts.push({
      label: concentration.notable ? "Concentration" : "Largest name",
      body: `${concentration.symbol} is ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)} all in${concentration.understated_by ? ", including hidden exposure" : ""}.`,
      tone: concentration.notable ? "warn" : "good",
    });
  } else if (decisionCandidate?.targetKind === "cluster") {
    facts.push({
      label: "Decision frame",
      body: `This record applies to ${decisionCandidate.symbols.join(", ")} as one named cluster. Unrelated holdings keep their own targets.`,
      tone: "accent",
    });
  } else {
    facts.push({
      label: "Decision frame",
      body: "No single company is driving the screen, so the target can stay focused on asset mix or a hold/watch record.",
      tone: "good",
    });
  }
  if (taxCost?.status) {
    facts.push({
      label: "Tax data",
      body: taxCost.status === "pass"
        ? `${pct(taxCost.lotCoverage, 0)} of tax lots are mapped for route pricing.`
        : `${pct(taxCost.lotCoverage, 0)} of tax lots are mapped; ${money(taxCost.unmappedValue ?? null, taxCost.currency ?? currency)} is outside the precise sale math.`,
      tone: taxCost.status === "pass" ? "good" : "warn",
    });
  }
  if (route) {
    const priced = route.routes
      .map((r) => r.total_cost_of_route ?? r.total_estimated_tax)
      .filter((n): n is number => typeof n === "number" && Number.isFinite(n));
    const low = priced.length ? Math.min(...priced) : null;
    const high = priced.length ? Math.max(...priced) : null;
    facts.push({
      label: "Route facts",
      body: route.already_at_target
        ? "The current book is already close enough to the saved target."
        : low != null && high != null
          ? `Route costs span ${money(low, currency)} to ${money(high, currency)} before the final decision is saved.`
          : "Route pricing is available, but some costs could not be fully estimated.",
      tone: route.already_at_target ? "good" : "accent",
    });
    if ((route.lots_approaching_long_term?.length ?? 0) > 0) {
      facts.push({
        label: "Date to respect",
        body: `${route.lots_approaching_long_term?.length ?? 0} lot${route.lots_approaching_long_term?.length === 1 ? "" : "s"} change tax treatment soon.`,
        tone: "warn",
      });
    }
  }
  if (routeChoice) {
    facts.push({
      label: "Accepted route",
      body: `${routeChoice.label}${routeChoice.totalCost != null ? ` at ${money(routeChoice.totalCost, currency)} estimated explicit cost` : ""}. This route choice will be saved with the decision evidence.`,
      tone: "accent",
    });
  }

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.microLabel}>{mode === "target" ? "Inputs to this target" : "Facts to write into the record"}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "70ch" }}>
            {mode === "target"
              ? "These are the portfolio facts the target should respect before Dawo prices the route."
              : "These are the route and portfolio facts the saved decision should explain, so Monitor is specific to this decision."}
          </div>
        </div>
        <div style={{ display: "grid", gap: 8 }}>
          {facts.map((fact) => (
            <div key={fact.label} style={{ display: "grid", gap: 3, borderLeft: `3px solid ${fact.tone === "good" ? "var(--tone-good)" : fact.tone === "warn" ? "var(--tone-warn)" : "var(--accent)"}`, paddingLeft: 10 }}>
              <div style={{ ...TYPE.microLabel, fontSize: "0.62rem" }}>{fact.label}</div>
              <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.55 }}>{fact.body}</div>
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}

function DecisionSummaryCard({
  mode,
  impact,
}: {
  mode: "target" | "final";
  impact: PlanDecisionImpact;
}) {
  const reduced = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const hiddenLine = impact.hidden.themeWeight != null
    ? `${pct(impact.hidden.themeWeight, 1)} still tied to ${impact.hidden.themeLabel ?? "the same theme"}`
    : impact.hidden.correlatedWeight != null
      ? `${pct(impact.hidden.correlatedWeight, 1)} remains in highly correlated names`
      : "No related exposure cluster found yet";
  const facts = [
    {
      label: "Target size",
      body: reduced || added
        ? `${impact.symbol ?? "The largest holding"} moves from ${pct(impact.currentWeight, 1)} to ${pct(impact.targetWeight, 1)}.`
        : `${impact.symbol ?? "The largest holding"} stays at ${pct(impact.currentWeight, 1)} under this draft.`,
    },
    {
      label: "Capital affected",
      body: added
        ? `${money(impact.dollarsAdded, impact.currency)} would be added; ${money(impact.dollarsKept, impact.currency)} would be held in the name after the add.`
        : reduced
        ? `${money(impact.dollarsReduced, impact.currency)} would be freed up; ${money(impact.dollarsKept, impact.currency)} remains in the name.`
        : "No sale amount is implied yet.",
    },
    {
      label: "Cost read",
      body: added
        ? "No sale tax is created by the add, but the added size should be checked against research support, funding source, and related exposure."
        : reduced && impact.taxPoint
        ? `${money(impact.taxPoint.total_cost, impact.currency)} estimated all-in cost at the nearest mapped row, with ${pct(impact.taxCoverage, 0)} lot coverage.`
        : "Choose a lower target size to price the tax-cost row.",
    },
    {
      label: "Research read",
      body: impact.evidence.driverLabel
        ? `${impact.evidence.label}: ${impact.evidence.driverLabel}.`
        : impact.evidence.label,
    },
    {
      label: "Related exposure",
      body: hiddenLine,
    },
    {
      label: "Replacement intent",
      body: impact.replacement.read,
    },
  ];

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.microLabel}>{mode === "target" ? "What this target means" : "Evidence going into the record"}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "72ch" }}>
            {mode === "target"
              ? "These live facts move with the target. Price the route only when they describe the decision you actually want Dawo to calculate."
              : "These are the facts Dawo will attach to the saved decision so the watch rules are specific, not generic."}
          </div>
        </div>
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }}>
          {facts.map((fact) => (
            <div key={fact.label} style={{ display: "grid", gap: 4, border: "1px solid var(--border)", borderRadius: 8, padding: "9px 10px", background: "var(--card2)" }}>
              <div style={TYPE.microLabel}>{fact.label}</div>
              <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{fact.body}</div>
            </div>
          ))}
        </div>
        {impact.dataGaps.length > 0 && (
          <Caveat>Before finalizing, resolve or acknowledge: {impact.dataGaps.join(", ")}.</Caveat>
        )}
      </div>
    </Card>
  );
}

function DecisionRecordPreview({
  decisionStatement,
  decisionImpact,
  route,
  routeChoice,
  revisit,
  suggestedRevisit,
  nameLimit,
  currency,
  personalNote,
  watchConditions,
  decisionCandidate,
  clusterTargetWeight,
}: {
  decisionStatement: string;
  decisionImpact?: PlanDecisionImpact | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  revisit: string[];
  suggestedRevisit: string[];
  nameLimit: number | null;
  currency: string;
  personalNote: string;
  watchConditions: DecisionWatchCondition[];
  decisionCandidate?: WorkspaceDecisionCandidate | null;
  clusterTargetWeight?: number | null;
}) {
  const watchLines = revisit.length > 0 ? revisit : suggestedRevisit;
  const decisionLine = decisionStatement;
  const routeLine = routeChoice
    ? `${routeChoice.label}${routeChoice.totalCost != null ? `, with ${money(routeChoice.totalCost, currency)} estimated explicit cost` : ""}.`
    : route?.already_at_target
      ? "No trade is required; the record watches the reason for keeping the current size."
      : "Choose a route before saving so the record includes the accepted tax and timing trade-off.";
  const limitLine = decisionCandidate?.targetKind === "cluster"
    ? `${decisionCandidate.symbols.join(", ")} share a ${pct(clusterTargetWeight, 1)} combined maximum; unrelated holdings have no limit from this record.`
    : decisionImpact?.symbol && decisionImpact.targetWeight != null
      ? `${decisionImpact.symbol} at no more than ${pct(decisionImpact.targetWeight, 1)} is part of this record.`
    : nameLimit != null
      ? `No single company above ${nameLimit}% is part of the record.`
      : "No single-company limit is written yet; the record will rely on mix drift and authored watch rules.";

  return (
    <Card className="decisionRecordPreview">
      <div className="decisionRecordPreviewHeader">
        <div>
          <div style={TYPE.microLabel}>Decision record</div>
          <h2>{decisionLine}</h2>
        </div>
        <span className={revisit.length > 0 ? "is-ready" : "is-needed"}>
          {revisit.length > 0 ? `${watchConditions.length} watch conditions` : "Add one condition to save"}
        </span>
      </div>

      <div className="decisionRecordPreviewSummary">
        <PreviewFact label="Accepted route" body={routeLine} />
        <PreviewFact label="Size rule" body={limitLine} />
        <PreviewFact
          label="Estimated tax"
          body={routeChoice?.estimatedTax != null
            ? `${money(routeChoice.estimatedTax, currency)} on the accepted route.`
            : decisionImpact?.taxPoint?.estimated_tax != null
              ? `${money(decisionImpact.taxPoint.estimated_tax, currency)} at the selected target.`
              : "Not estimated from complete lots."}
        />
      </div>

      <details className="decisionRecordPreviewDetails">
        <summary>Review record details</summary>
        <div className="decisionRecordPreviewDetailGrid">
          <PreviewFact
            label="Evidence used"
            body={decisionImpact?.evidence.driverLabel
              ? decisionImpact.evidence.priceNeedsStatus === "outside_model_range"
                ? `${decisionImpact.evidence.driverLabel}: single-driver solve outside the model's useful range; use the latest print, trend, and full read as context.`
                : `${decisionImpact.evidence.driverLabel}: latest ${pct(decisionImpact.evidence.lastPrint, 1)}, trend ${pct(decisionImpact.evidence.trend, 1)}, price needs ${pct(decisionImpact.evidence.priceNeeds, 1)}.`
              : decisionImpact?.evidence.detail ?? "Portfolio target and route arithmetic are attached when saved."}
          />
          <PreviewFact
            label="Alternatives considered"
            body={route?.routes?.length
              ? `Hold plus ${route.routes.map((candidate) => candidate.label).join(", ")}.`
              : route?.already_at_target ? "Hold with no trade." : "Hold and the available route choices."}
          />
          <div className="decisionRecordWatchPreview">
            <div style={TYPE.microLabel}>Monitor conditions</div>
            {watchLines.length > 0 ? watchLines.slice(0, 3).map((line) => <p key={line}>{line}</p>) : (
              <p className="is-needed">Add at least one condition below so Dawo knows what should bring this record back.</p>
            )}
          </div>
          {personalNote.trim() && <PreviewFact label="Personal note" body={personalNote.trim()} />}
        </div>
      </details>
    </Card>
  );
}

function PreviewFact({ label, body }: { label: string; body: string }) {
  return (
    <div className="decisionRecordPreviewFact">
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{body}</div>
    </div>
  );
}
