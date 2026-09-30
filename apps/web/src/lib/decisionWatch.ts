import type { Decision } from "@/lib/client";
import type { ConvictionCoverage } from "@/lib/types";

export type DecisionConditionPurpose = "increase" | "trim" | "reconsider";
export type DecisionWatchConditionKind =
  | "position_max"
  | "driver_bar"
  | "cluster_max"
  | "tax_date"
  | "review_date"
  | "authored";

export type DecisionWatchCondition = {
  id: string;
  kind: DecisionWatchConditionKind;
  purpose: DecisionConditionPurpose;
  label: string;
  condition: string;
  symbol?: string | null;
  threshold?: number | null;
  baseline?: number | null;
  driver_id?: string | null;
  driver_label?: string | null;
  saved_bar?: number | null;
  saved_print?: number | null;
  saved_state?: string | null;
  symbols?: string[];
  due_on?: string | null;
  source?: string | null;
};

export type DecisionRecordAlternative = {
  id: string;
  label: string;
  selected: boolean;
  estimated_tax?: number | null;
  total_cost?: number | null;
  consequence?: string | null;
};

export type DecisionRecordSummary = {
  statement?: string | null;
  decided_at?: string | null;
  personal_note?: string | null;
  estimated_tax_cost?: number | null;
  evidence_used?: Array<{ label: string; detail: string; source?: string | null }>;
  alternatives_considered?: DecisionRecordAlternative[];
};

export type DecisionWatchNotification = {
  id: string;
  kind: DecisionWatchConditionKind;
  status: "attention" | "changed" | "watching" | "manual" | "unavailable";
  title: string;
  whatChanged: string;
  whyItMatters: string;
  action: string;
  purpose: DecisionConditionPurpose;
};

const EPSILON = 0.0005;

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function evidenceObject(decision: Decision): Record<string, any> {
  return decision.evidence && typeof decision.evidence === "object" ? decision.evidence : {};
}

export function decisionRecordSummary(decision: Decision): DecisionRecordSummary | null {
  const value = evidenceObject(decision).decision_record;
  return value && typeof value === "object" ? value as DecisionRecordSummary : null;
}

export function decisionWatchConditions(decision: Decision): DecisionWatchCondition[] {
  const evidence = evidenceObject(decision);
  const saved = Array.isArray(evidence.watch_conditions)
    ? evidence.watch_conditions.filter((item: unknown) => item && typeof item === "object") as DecisionWatchCondition[]
    : [];
  if (saved.length > 0) return saved;

  const fallback: DecisionWatchCondition[] = [];
  const symbol = String(decision.symbol || "").toUpperCase();
  const target = finite(decision.target?.position_targets?.[symbol]);
  const impact = evidence.live_decision_impact || {};
  const baseline = finite(impact.current_weight);
  if (symbol && symbol !== "PORTFOLIO" && target != null) {
    fallback.push({
      id: `${decision.id}:position`,
      kind: "position_max",
      purpose: "trim",
      label: `${symbol} position size`,
      condition: `${symbol} exceeds the recorded ${(target * 100).toFixed(1)}% maximum.`,
      symbol,
      threshold: target,
      baseline,
      source: "Saved position target",
    });
  }
  const lines = decision.revisit_conditions?.length
    ? decision.revisit_conditions
    : decision.revisit_condition
      ? [decision.revisit_condition]
      : [];
  lines.forEach((condition, index) => fallback.push({
    id: `${decision.id}:authored:${index}`,
    kind: "authored",
    purpose: inferConditionPurpose(condition),
    label: "Your written condition",
    condition,
    symbol: symbol && symbol !== "PORTFOLIO" ? symbol : null,
    source: "Decision record",
  }));
  return fallback;
}

export function inferConditionPurpose(condition: string): DecisionConditionPurpose {
  const value = condition.toLowerCase();
  if (/clear|improv|recover|cross(?:es)? above|rises? above|justify increasing|add/.test(value)) return "increase";
  if (/fall|drop|below|exceed|above (?:my|the|\d)|trim|reduce|margin.*under/.test(value)) return "trim";
  return "reconsider";
}

function holdingFor(coverage: ConvictionCoverage | null | undefined, symbol: string | null | undefined) {
  const wanted = String(symbol || "").toUpperCase();
  return coverage?.holdings?.find((holding) => holding.symbol.toUpperCase() === wanted) ?? null;
}

function purposeAction(purpose: DecisionConditionPurpose): string {
  if (purpose === "increase") return "Reconsider whether the saved maximum still fits; this is evidence to review, not an automatic increase.";
  if (purpose === "trim") return "Reopen the decision now and check whether the recorded trim or limit still fits before acting.";
  return "Reopen the record and compare the new fact with the reason you saved before changing course.";
}

function fmtPct(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "unknown" : `${(value * 100).toFixed(1)}%`;
}

function positionNotification(
  condition: DecisionWatchCondition,
  coverage: ConvictionCoverage | null | undefined,
): DecisionWatchNotification {
  const holding = holdingFor(coverage, condition.symbol);
  const current = finite(holding?.weight_pct);
  const threshold = finite(condition.threshold);
  const baseline = finite(condition.baseline);
  const weight = current == null ? null : current / 100;
  const base = {
    id: condition.id,
    kind: condition.kind,
    purpose: condition.purpose,
  } as const;
  if (weight == null || threshold == null) {
    return {
      ...base,
      status: "unavailable",
      title: `${condition.label} could not be checked`,
      whatChanged: "Current portfolio weight is unavailable.",
      whyItMatters: condition.condition,
      action: "Restore the portfolio data before treating this condition as quiet.",
    };
  }
  const crossed = weight > threshold + 0.005;
  const wasInside = baseline != null && baseline <= threshold + 0.005;
  const expandedFromSave = baseline != null && weight > baseline + 0.005;
  const reachedTarget = baseline != null && baseline > threshold + 0.005 && weight <= threshold + 0.005;
  if (crossed && (wasInside || expandedFromSave)) {
    return {
      ...base,
      status: "attention",
      title: `${condition.symbol} is above the recorded maximum`,
      whatChanged: `${condition.symbol} is now ${fmtPct(weight)}, versus ${fmtPct(baseline)} when saved and a ${fmtPct(threshold)} maximum.`,
      whyItMatters: "The portfolio is carrying more single-name risk than the decision record allowed.",
      action: purposeAction(condition.purpose),
    };
  }
  if (reachedTarget) {
    return {
      ...base,
      status: "changed",
      title: `${condition.symbol} reached the recorded size`,
      whatChanged: `Exposure moved from ${fmtPct(baseline)} to ${fmtPct(weight)}, now within the ${fmtPct(threshold)} maximum.`,
      whyItMatters: "The planned concentration reduction is now reflected in the portfolio.",
      action: "No new action is warranted; keep watching for re-expansion or a change in the evidence.",
    };
  }
  if (crossed && baseline != null && baseline > threshold + 0.005) {
    return {
      ...base,
      status: "watching",
      title: `${condition.symbol} route is still in progress`,
      whatChanged: `Exposure is ${fmtPct(weight)} versus ${fmtPct(baseline)} when the decision was saved.`,
      whyItMatters: `The ${fmtPct(threshold)} maximum has not been reached yet, but there is no new breach beyond the saved starting point.`,
      action: "Continue the accepted route; reopen only if exposure expands or the route no longer fits.",
    };
  }
  return {
    ...base,
    status: "watching",
    title: `${condition.symbol} remains inside the recorded maximum`,
    whatChanged: `Current exposure is ${fmtPct(weight)} against a ${fmtPct(threshold)} maximum.`,
    whyItMatters: "The saved size rule still holds.",
    action: "No action is warranted from this condition.",
  };
}

function driverNotification(
  condition: DecisionWatchCondition,
  coverage: ConvictionCoverage | null | undefined,
): DecisionWatchNotification {
  const holding = holdingFor(coverage, condition.symbol);
  const rests = holding?.rests_on;
  const base = { id: condition.id, kind: condition.kind, purpose: condition.purpose } as const;
  if (!rests || (condition.driver_id && rests.driver_id !== condition.driver_id)) {
    return {
      ...base,
      status: "unavailable",
      title: `${condition.driver_label || "Evidence bar"} could not be checked`,
      whatChanged: "The current read does not expose the driver saved with this decision.",
      whyItMatters: "Without the same driver, Dawo cannot honestly claim the condition stayed quiet.",
      action: "Refresh the company read before relying on this monitor.",
    };
  }
  const currentPrint = finite(rests.last_print);
  const currentBar = finite(rests.bar);
  const savedPrint = finite(condition.saved_print);
  const savedBar = finite(condition.saved_bar);
  if (currentPrint == null || currentBar == null) {
    return {
      ...base,
      status: "unavailable",
      title: `${condition.driver_label || rests.label} is missing a comparable print`,
      whatChanged: "The latest reported value or comparable model stress is unavailable.",
      whyItMatters: condition.condition,
      action: "Wait for a sourced print or refresh the read; do not infer a signal from missing data.",
    };
  }
  const currentClears = currentPrint >= currentBar;
  const savedCleared = savedPrint != null && savedBar != null ? savedPrint >= savedBar : condition.saved_state === "cleared" || condition.saved_state === "above";
  const printChanged = savedPrint == null || Math.abs(currentPrint - savedPrint) > EPSILON;
  const barChanged = savedBar != null && Math.abs(currentBar - savedBar) > EPSILON;
  const label = condition.driver_label || rests.label;
  if (printChanged && currentClears !== savedCleared) {
    const cleared = currentClears;
    return {
      ...base,
      status: cleared ? "changed" : "attention",
      title: `${label} ${cleared ? "cleared" : "fell below"} the saved stress level`,
      whatChanged: `The latest print is ${fmtPct(currentPrint)} against a ${fmtPct(currentBar)} single-driver stress; it was ${fmtPct(savedPrint)} against ${fmtPct(savedBar)} when saved.`,
      whyItMatters: cleared
        ? "The operating evidence now clears a hurdle it previously missed, which can change the case for the recorded size."
        : "The operating evidence no longer clears the hurdle supporting the saved position size.",
      action: purposeAction(cleared ? "increase" : "trim"),
    };
  }
  if (printChanged || barChanged) {
    return {
      ...base,
      status: "changed",
      title: `${label} updated without changing the decision signal`,
      whatChanged: `The latest print is ${fmtPct(currentPrint)} and the current single-driver stress is ${fmtPct(currentBar)}.`,
      whyItMatters: `The evidence remains ${currentClears ? "above" : "below"} the saved stress level, so the saved sizing logic has not flipped.`,
      action: "Review the new evidence, but no size change is warranted by this condition alone.",
    };
  }
  return {
    ...base,
    status: "watching",
    title: `${label} has not changed`,
    whatChanged: `The saved print remains ${fmtPct(currentPrint)} against a ${fmtPct(currentBar)} single-driver stress.`,
    whyItMatters: condition.condition,
    action: "No action is warranted until a new print or a materially different model stress arrives.",
  };
}

function clusterNotification(
  condition: DecisionWatchCondition,
  coverage: ConvictionCoverage | null | undefined,
): DecisionWatchNotification {
  const wanted = new Set((condition.symbols || []).map((symbol) => symbol.toUpperCase()));
  const available = (coverage?.holdings || []).filter((holding) => wanted.has(holding.symbol.toUpperCase()) && finite(holding.weight_pct) != null);
  const base = { id: condition.id, kind: condition.kind, purpose: condition.purpose } as const;
  if (!wanted.size || !available.length) {
    return {
      ...base,
      status: "unavailable",
      title: `${condition.label} could not be checked`,
      whatChanged: "The holdings behind this saved cluster are unavailable.",
      whyItMatters: condition.condition,
      action: "Restore holdings coverage before treating cluster exposure as quiet.",
    };
  }
  const current = available.reduce((sum, holding) => sum + Number(holding.weight_pct || 0) / 100, 0);
  const baseline = finite(condition.baseline);
  const threshold = finite(condition.threshold);
  const crossed = threshold != null && current > threshold + 0.005;
  const expanded = baseline != null && current > baseline + 0.01;
  if (crossed || expanded) {
    return {
      ...base,
      status: "attention",
      title: `${condition.label} re-expanded`,
      whatChanged: `Tracked cluster exposure is now ${fmtPct(current)}, versus ${fmtPct(baseline)} when saved${threshold != null ? ` and a ${fmtPct(threshold)} review line` : ""}.`,
      whyItMatters: "A ticker-level trim may no longer reduce the underlying portfolio bet as intended.",
      action: "Reopen the decision and inspect which correlated holding rebuilt the exposure before changing any one position.",
    };
  }
  return {
    ...base,
    status: "watching",
    title: `${condition.label} has not re-expanded`,
    whatChanged: `Tracked cluster exposure is ${fmtPct(current)} versus ${fmtPct(baseline)} when saved.`,
    whyItMatters: "The broader bet remains consistent with the recorded decision.",
    action: "No action is warranted from cluster exposure.",
  };
}

function taxDateNotification(condition: DecisionWatchCondition, now: Date): DecisionWatchNotification {
  const due = condition.due_on ? new Date(condition.due_on) : null;
  const base = { id: condition.id, kind: condition.kind, purpose: condition.purpose } as const;
  if (!due || Number.isNaN(due.getTime())) {
    return {
      ...base,
      status: "unavailable",
      title: "The saved tax date could not be checked",
      whatChanged: "The record does not contain a valid lower-tax date.",
      whyItMatters: condition.condition,
      action: "Reprice the route before relying on tax timing.",
    };
  }
  const days = Math.ceil((due.getTime() - now.getTime()) / 86_400_000);
  if (days <= 0) {
    return {
      ...base,
      status: "attention",
      title: `${condition.symbol || "A lot"} reached its lower-tax date`,
      whatChanged: `The saved tax-lot date arrived on ${due.toLocaleDateString()}.`,
      whyItMatters: "The cost of the wait path may now be materially different from the estimate in the record.",
      action: "Reprice the route now; the date warrants a fresh comparison, not an automatic sale.",
    };
  }
  return {
    ...base,
    status: "watching",
    title: `${condition.symbol || "Tax lot"} lower-tax date is ${days} day${days === 1 ? "" : "s"} away`,
    whatChanged: `The saved date is ${due.toLocaleDateString()}; it has not arrived yet.`,
    whyItMatters: "Waiting may still change the after-tax route economics.",
    action: "No action is warranted by the date yet.",
  };
}

function reviewDateNotification(condition: DecisionWatchCondition, now: Date): DecisionWatchNotification {
  const due = condition.due_on ? new Date(condition.due_on) : null;
  const base = { id: condition.id, kind: condition.kind, purpose: condition.purpose } as const;
  if (!due || Number.isNaN(due.getTime())) {
    return {
      ...base,
      status: "unavailable",
      title: "The scheduled review date is unavailable",
      whatChanged: "This record does not contain a valid review date.",
      whyItMatters: "A time-based decision should not remain quiet indefinitely.",
      action: "Set a review cadence on the decision record.",
    };
  }
  const days = Math.ceil((due.getTime() - now.getTime()) / 86_400_000);
  if (days <= 0) {
    return {
      ...base,
      status: "attention",
      title: "The scheduled decision review is due",
      whatChanged: `The review date arrived on ${due.toLocaleDateString()}.`,
      whyItMatters: condition.condition,
      action: "Reopen the saved reason, current evidence, target, and route before carrying the decision forward.",
    };
  }
  return {
    ...base,
    status: "watching",
    title: `Scheduled review in ${days} day${days === 1 ? "" : "s"}`,
    whatChanged: `The next review is ${due.toLocaleDateString()}.`,
    whyItMatters: "The record has a time-based backstop even if no connected threshold changes.",
    action: "No action is warranted before the review unless another saved condition changes.",
  };
}

export function buildDecisionWatchNotifications(
  decision: Decision,
  coverage?: ConvictionCoverage | null,
  now = new Date(),
): DecisionWatchNotification[] {
  return decisionWatchConditions(decision).map((condition) => {
    if (condition.kind === "position_max") return positionNotification(condition, coverage);
    if (condition.kind === "driver_bar") return driverNotification(condition, coverage);
    if (condition.kind === "cluster_max") return clusterNotification(condition, coverage);
    if (condition.kind === "tax_date") return taxDateNotification(condition, now);
    if (condition.kind === "review_date") return reviewDateNotification(condition, now);
    return {
      id: condition.id,
      kind: condition.kind,
      purpose: condition.purpose,
      status: "manual",
      title: condition.label || "Your written condition",
      whatChanged: condition.condition,
      whyItMatters: `You recorded this as a condition that could justify ${condition.purpose === "increase" ? "increasing" : condition.purpose === "trim" ? "trimming" : "reconsidering"} the position.`,
      action: "Dawo cannot verify this condition from connected data yet; mark it during review rather than assuming it stayed quiet.",
    };
  });
}

export function primaryDecisionNotification(notifications: DecisionWatchNotification[]): DecisionWatchNotification | null {
  return notifications.find((item) => item.status === "attention")
    ?? notifications.find((item) => item.status === "changed")
    ?? notifications.find((item) => item.status === "unavailable")
    ?? notifications[0]
    ?? null;
}
