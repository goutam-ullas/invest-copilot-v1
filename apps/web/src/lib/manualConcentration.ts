export const MANUAL_CHECK_STORAGE_KEY = "dawo_manual_concentration_check";
export const SAVED_REVISIT_TRIGGERS_KEY = "dawo_saved_revisit_triggers";
export const SAVED_REVISIT_TRIGGER_EVENT = "dawo-saved-revisit-trigger";
export const MANUAL_CHECK_COMPLETED_EVENT = "dawo-manual-check-completed";

export type ManualCheckMode = "rsu" | "taxable";

export type TriggerKind =
  | "vest_date"
  | "long_term_date"
  | "driver_print"
  | "policy_band"
  | "year_end"
  | "life_change";

export type ManualConcentrationInput = {
  symbol: string;
  mode: ManualCheckMode;
  portfolioValue: number;
  directPositionValue: number;
  unvestedGrantValue: number;
  fundLookthroughValue: number;
  costBasis: number;
  shortTermValue: number;
  targetWeightPct: number;
  estimatedTaxRatePct: number;
};

export type ManualConcentrationResult = {
  symbol: string;
  allInValue: number;
  exposurePct: number;
  targetWeightPct: number;
  targetValue: number;
  amountAboveTarget: number;
  sellableNow: number;
  estimatedRealizedGain: number;
  estimatedTax: number;
  netMovedAfterTax: number;
  shortTermShareOfPosition: number;
  grantShareOfExposure: number;
  status: "inside_band" | "watch_grants" | "tax_timing" | "map_now";
};

export type SavedRevisitTrigger = {
  id: string;
  symbol: string;
  kind: TriggerKind;
  label: string;
  date: string | null;
  note: string;
  exposurePct: number;
  targetWeightPct: number;
  createdAt: string;
  source: "manual_check";
};

export type RevisitTriggerState = "due" | "upcoming" | "watching";

export type ClassifiedRevisitTrigger = SavedRevisitTrigger & {
  state: RevisitTriggerState;
  daysUntil: number | null;
  stateLabel: string;
  timingLabel: string;
};

const TRIGGER_LABELS: Record<TriggerKind, string> = {
  vest_date: "Vest date",
  long_term_date: "Long-term date",
  driver_print: "Driver print",
  policy_band: "Policy band",
  year_end: "Year-end",
  life_change: "Life change",
};

const UPCOMING_WINDOW_DAYS = 45;

function cleanNumber(value: number): number {
  return Number.isFinite(value) ? Math.max(0, value) : 0;
}

function clampPct(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(100, Math.max(0, value));
}

export function triggerLabel(kind: TriggerKind): string {
  return TRIGGER_LABELS[kind] ?? "Trigger";
}

export function calculateManualConcentrationCheck(input: ManualConcentrationInput): ManualConcentrationResult {
  const symbol = (input.symbol || "Holding").trim().toUpperCase();
  const portfolioValue = cleanNumber(input.portfolioValue);
  const directPositionValue = cleanNumber(input.directPositionValue);
  const unvestedGrantValue = input.mode === "rsu" ? cleanNumber(input.unvestedGrantValue) : 0;
  const fundLookthroughValue = cleanNumber(input.fundLookthroughValue);
  const costBasis = cleanNumber(input.costBasis);
  const shortTermValue = Math.min(directPositionValue, cleanNumber(input.shortTermValue));
  const targetWeightPct = clampPct(input.targetWeightPct);
  const estimatedTaxRate = clampPct(input.estimatedTaxRatePct) / 100;

  const allInValue = directPositionValue + unvestedGrantValue + fundLookthroughValue;
  const exposurePct = portfolioValue > 0 ? (allInValue / portfolioValue) * 100 : 0;
  const targetValue = portfolioValue * (targetWeightPct / 100);
  const amountAboveTarget = Math.max(0, allInValue - targetValue);
  const sellableNow = Math.min(directPositionValue, amountAboveTarget);
  const unrealizedGain = Math.max(0, directPositionValue - costBasis);
  const gainRatio = directPositionValue > 0 ? unrealizedGain / directPositionValue : 0;
  const estimatedRealizedGain = sellableNow * gainRatio;
  const estimatedTax = estimatedRealizedGain * estimatedTaxRate;
  const netMovedAfterTax = Math.max(0, sellableNow - estimatedTax);
  const shortTermShareOfPosition = directPositionValue > 0 ? shortTermValue / directPositionValue : 0;
  const grantShareOfExposure = allInValue > 0 ? unvestedGrantValue / allInValue : 0;

  let status: ManualConcentrationResult["status"] = "map_now";
  if (exposurePct <= targetWeightPct) status = "inside_band";
  else if (sellableNow <= 0 && amountAboveTarget > 0) status = "watch_grants";
  else if (shortTermShareOfPosition >= 0.2) status = "tax_timing";

  return {
    symbol,
    allInValue,
    exposurePct,
    targetWeightPct,
    targetValue,
    amountAboveTarget,
    sellableNow,
    estimatedRealizedGain,
    estimatedTax,
    netMovedAfterTax,
    shortTermShareOfPosition,
    grantShareOfExposure,
    status,
  };
}

export function readSavedRevisitTriggers(storage: Pick<Storage, "getItem">): SavedRevisitTrigger[] {
  try {
    const raw = storage.getItem(SAVED_REVISIT_TRIGGERS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is SavedRevisitTrigger => (
        Boolean(item)
        && typeof item.id === "string"
        && typeof item.symbol === "string"
        && typeof item.kind === "string"
        && typeof item.label === "string"
        && typeof item.note === "string"
        && typeof item.createdAt === "string"
      ))
      .slice(0, 10);
  } catch {
    return [];
  }
}

export function writeSavedRevisitTriggers(storage: Pick<Storage, "setItem">, triggers: SavedRevisitTrigger[]) {
  storage.setItem(SAVED_REVISIT_TRIGGERS_KEY, JSON.stringify(triggers.slice(0, 10)));
}

function parseDateOnly(value: string | null): Date | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function todayUtc(today: Date): Date {
  return new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
}

function dayDiff(target: Date, today: Date): number {
  const ms = target.getTime() - todayUtc(today).getTime();
  return Math.round(ms / 86_400_000);
}

export function classifySavedRevisitTrigger(
  trigger: SavedRevisitTrigger,
  today: Date = new Date(),
): ClassifiedRevisitTrigger {
  const date = parseDateOnly(trigger.date);
  const daysUntil = date ? dayDiff(date, today) : null;
  const policyBandAlreadyBreached =
    trigger.kind === "policy_band" && trigger.exposurePct > trigger.targetWeightPct;

  let state: RevisitTriggerState = "watching";
  if (policyBandAlreadyBreached || (daysUntil != null && daysUntil <= 0)) {
    state = "due";
  } else if (daysUntil != null && daysUntil <= UPCOMING_WINDOW_DAYS) {
    state = "upcoming";
  }

  const stateLabel = state === "due" ? "Due now" : state === "upcoming" ? "Upcoming" : "Watching";
  let timingLabel = "No date set";
  if (daysUntil != null) {
    if (daysUntil < 0) timingLabel = `${Math.abs(daysUntil)}d overdue`;
    else if (daysUntil === 0) timingLabel = "today";
    else timingLabel = `in ${daysUntil}d`;
  } else if (policyBandAlreadyBreached) {
    timingLabel = "above saved band";
  }

  return {
    ...trigger,
    state,
    daysUntil,
    stateLabel,
    timingLabel,
  };
}

export function classifySavedRevisitTriggers(
  triggers: SavedRevisitTrigger[],
  today: Date = new Date(),
): ClassifiedRevisitTrigger[] {
  const rank: Record<RevisitTriggerState, number> = { due: 0, upcoming: 1, watching: 2 };
  return triggers
    .map((trigger) => classifySavedRevisitTrigger(trigger, today))
    .sort((a, b) => {
      const stateDelta = rank[a.state] - rank[b.state];
      if (stateDelta !== 0) return stateDelta;
      const aDays = a.daysUntil ?? Number.POSITIVE_INFINITY;
      const bDays = b.daysUntil ?? Number.POSITIVE_INFINITY;
      if (aDays !== bDays) return aDays - bDays;
      return b.createdAt.localeCompare(a.createdAt);
    });
}
