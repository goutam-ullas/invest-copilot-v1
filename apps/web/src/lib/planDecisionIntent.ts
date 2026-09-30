"use client";

export type DecisionPathAction = "hold" | "trim" | "add" | "watch";
export type PriceNeedsStatus = "usable" | "outside_model_range" | "unavailable";

export type DecisionPathIntent = {
  symbol: string;
  action: DecisionPathAction;
  source: "symbol_decision_path";
  held: boolean;
  currentWeight: number | null;
  currentWeightPct: number | null;
  driverId: string | null;
  driverLabel: string | null;
  unit: string | null;
  priceNeeds: number | null;
  priceNeedsStatus?: PriceNeedsStatus;
  trend: number | null;
  lastPrint: number | null;
  userValues: Record<string, number>;
  createdAt: string;
};

export const PLAN_DECISION_INTENT_KEY = "dawo_plan_decision_intent";
export const PLAN_DECISION_INTENT_EVENT = "dawo-plan-decision-intent";

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function normalizePriceNeedsStatus(value: unknown, priceNeeds: number | null): PriceNeedsStatus {
  if (value === "usable" || value === "outside_model_range" || value === "unavailable") return value;
  if (priceNeeds == null) return "unavailable";
  return Math.abs(priceNeeds) > 1 ? "outside_model_range" : "usable";
}

function normalizeIntent(raw: unknown): DecisionPathIntent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Partial<DecisionPathIntent>;
  const symbol = String(obj.symbol || "").trim().toUpperCase();
  const action = obj.action;
  if (!symbol || !["hold", "trim", "add", "watch"].includes(String(action))) return null;
  const values: Record<string, number> = {};
  const rawValues = obj.userValues && typeof obj.userValues === "object" ? obj.userValues : {};
  for (const [key, value] of Object.entries(rawValues)) {
    if (typeof value === "number" && Number.isFinite(value)) values[key] = value;
  }
  const priceNeeds = finiteNumber(obj.priceNeeds);
  return {
    symbol,
    action: action as DecisionPathAction,
    source: "symbol_decision_path",
    held: !!obj.held,
    currentWeight: finiteNumber(obj.currentWeight),
    currentWeightPct: finiteNumber(obj.currentWeightPct),
    driverId: obj.driverId ? String(obj.driverId) : null,
    driverLabel: obj.driverLabel ? String(obj.driverLabel) : null,
    unit: obj.unit ? String(obj.unit) : null,
    priceNeeds,
    priceNeedsStatus: normalizePriceNeedsStatus(obj.priceNeedsStatus, priceNeeds),
    trend: finiteNumber(obj.trend),
    lastPrint: finiteNumber(obj.lastPrint),
    userValues: values,
    createdAt: obj.createdAt ? String(obj.createdAt) : new Date().toISOString(),
  };
}

export function getPlanDecisionIntent(): DecisionPathIntent | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(PLAN_DECISION_INTENT_KEY);
    if (!raw) return null;
    return normalizeIntent(JSON.parse(raw));
  } catch {
    return null;
  }
}

export function clearPlanDecisionIntent() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(PLAN_DECISION_INTENT_KEY);
  } catch {
    /* ignore storage failures */
  }
}

export function requestPlanDecisionFocus(intent: DecisionPathIntent) {
  if (typeof window === "undefined") return;
  const normalized = normalizeIntent(intent);
  if (!normalized) return;
  try {
    window.sessionStorage.setItem(PLAN_DECISION_INTENT_KEY, JSON.stringify(normalized));
  } catch {
    /* ignore storage failures */
  }
  try {
    window.dispatchEvent(new Event(PLAN_DECISION_INTENT_EVENT));
  } catch {
    /* ignore event failures */
  }
}
