export type DecisionAssistantContext = {
  version?: 1;
  stage: "lab" | "target" | "path" | "tracking";
  hasTarget: boolean;
  hasDecisionIntent?: boolean;
  focusTaxCostMap?: boolean;
  candidateId?: string | null;
  candidateType?: string | null;
  title?: string | null;
  question?: string | null;
  symbol?: string | null;
  action?: "increase" | "hold" | "reduce" | "reshape" | null;
  currentWeight?: number | null;
  targetWeight?: number | null;
  portfolioValue?: number | null;
  currency?: string | null;
  dollarsMoved?: number | null;
  dollarsKept?: number | null;
  drawdownBefore?: number | null;
  drawdownAfter?: number | null;
  replacement?: {
    mode?: string | null;
    label?: string | null;
    summary?: string | null;
    candidateSymbols?: string[];
    avoidSymbols?: string[];
  } | null;
  research?: {
    label?: string | null;
    detail?: string | null;
    state?: string | null;
    driverId?: string | null;
    driverLabel?: string | null;
    priceNeeds?: number | null;
    trend?: number | null;
    lastPrint?: number | null;
    source?: string | null;
  } | null;
  tax?: {
    available: boolean;
    estimatedTax?: number | null;
    totalCost?: number | null;
    sellValue?: number | null;
    lotCoverage?: number | null;
    lotsUsed?: number | null;
    waitDays?: number | null;
    lowerTaxDate?: string | null;
  } | null;
  relatedExposure?: {
    themeLabel?: string | null;
    themeWeight?: number | null;
    correlatedWeight?: number | null;
    correlatedNames?: Array<{ symbol: string; weight: number; correlation: number }>;
    sectorLabel?: string | null;
    sectorWeight?: number | null;
  } | null;
  route?: {
    label?: string | null;
    years?: number | null;
    totalCost?: number | null;
    estimatedTax?: number | null;
    exposureNote?: string | null;
  } | null;
  hasRecord?: boolean;
  missingData?: string[];
  updatedAt?: string | null;
};

function text(value: unknown, max = 500): string | null {
  return typeof value === "string" && value.trim() ? value.trim().slice(0, max) : null;
}

function number(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function weight(value: unknown): number | null {
  const parsed = number(value);
  return parsed != null && parsed >= 0 && parsed <= 1 ? parsed : null;
}

function symbols(value: unknown): string[] {
  return Array.from(new Set(
    (Array.isArray(value) ? value : [])
      .map((item) => text(item, 16)?.toUpperCase() ?? "")
      .filter(Boolean),
  )).slice(0, 12);
}

/** Keep the browser-persisted and API-bound decision context small, typed and
 * data-only. Unknown keys are dropped so workspace state cannot become an
 * accidental second prompt channel. */
export function normalizeDecisionAssistantContext(value: unknown): DecisionAssistantContext | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as DecisionAssistantContext;
  const stage = raw.stage === "target" || raw.stage === "path" || raw.stage === "tracking"
    ? raw.stage
    : "lab";
  const symbol = text(raw.symbol, 16)?.toUpperCase() ?? null;
  const action = raw.action === "increase" || raw.action === "hold" || raw.action === "reduce" || raw.action === "reshape"
    ? raw.action
    : null;
  const correlatedNames = (Array.isArray(raw.relatedExposure?.correlatedNames)
    ? raw.relatedExposure!.correlatedNames
    : [])
    .map((item) => ({
      symbol: text(item?.symbol, 16)?.toUpperCase() ?? "",
      weight: weight(item?.weight),
      correlation: number(item?.correlation),
    }))
    .filter((item): item is { symbol: string; weight: number; correlation: number } => (
      Boolean(item.symbol) && item.weight != null && item.correlation != null
    ))
    .slice(0, 8);

  return {
    version: 1,
    stage,
    hasTarget: raw.hasTarget === true,
    hasDecisionIntent: raw.hasDecisionIntent === true,
    focusTaxCostMap: raw.focusTaxCostMap === true,
    candidateId: text(raw.candidateId, 120),
    candidateType: text(raw.candidateType, 40),
    title: text(raw.title, 180),
    question: text(raw.question, 500),
    symbol,
    action,
    currentWeight: weight(raw.currentWeight),
    targetWeight: weight(raw.targetWeight),
    portfolioValue: number(raw.portfolioValue),
    currency: text(raw.currency, 8)?.toUpperCase() ?? null,
    dollarsMoved: number(raw.dollarsMoved),
    dollarsKept: number(raw.dollarsKept),
    drawdownBefore: number(raw.drawdownBefore),
    drawdownAfter: number(raw.drawdownAfter),
    replacement: raw.replacement ? {
      mode: text(raw.replacement.mode, 40),
      label: text(raw.replacement.label, 120),
      summary: text(raw.replacement.summary, 500),
      candidateSymbols: symbols(raw.replacement.candidateSymbols),
      avoidSymbols: symbols(raw.replacement.avoidSymbols),
    } : null,
    research: raw.research ? {
      label: text(raw.research.label, 240),
      detail: text(raw.research.detail, 800),
      state: text(raw.research.state, 40),
      driverId: text(raw.research.driverId, 120),
      driverLabel: text(raw.research.driverLabel, 180),
      priceNeeds: number(raw.research.priceNeeds),
      trend: number(raw.research.trend),
      lastPrint: number(raw.research.lastPrint),
      source: text(raw.research.source, 180),
    } : null,
    tax: raw.tax ? {
      available: raw.tax.available === true,
      estimatedTax: number(raw.tax.estimatedTax),
      totalCost: number(raw.tax.totalCost),
      sellValue: number(raw.tax.sellValue),
      lotCoverage: weight(raw.tax.lotCoverage),
      lotsUsed: number(raw.tax.lotsUsed),
      waitDays: number(raw.tax.waitDays),
      lowerTaxDate: text(raw.tax.lowerTaxDate, 40),
    } : null,
    relatedExposure: raw.relatedExposure ? {
      themeLabel: text(raw.relatedExposure.themeLabel, 180),
      themeWeight: weight(raw.relatedExposure.themeWeight),
      correlatedWeight: weight(raw.relatedExposure.correlatedWeight),
      correlatedNames,
      sectorLabel: text(raw.relatedExposure.sectorLabel, 120),
      sectorWeight: weight(raw.relatedExposure.sectorWeight),
    } : null,
    route: raw.route ? {
      label: text(raw.route.label, 180),
      years: number(raw.route.years),
      totalCost: number(raw.route.totalCost),
      estimatedTax: number(raw.route.estimatedTax),
      exposureNote: text(raw.route.exposureNote, 500),
    } : null,
    hasRecord: raw.hasRecord === true,
    missingData: (Array.isArray(raw.missingData) ? raw.missingData : [])
      .map((item) => text(item, 240) ?? "")
      .filter(Boolean)
      .slice(0, 12),
    updatedAt: text(raw.updatedAt, 40),
  };
}

export function decisionContextSummary(context: DecisionAssistantContext | null | undefined): string | null {
  if (!context) return null;
  const symbol = context.symbol?.toUpperCase() ?? null;
  const hasWeight = context.currentWeight != null || context.targetWeight != null;
  const title = hasWeight
    ? context.title?.replace(/\s*·\s*\d+(?:\.\d+)?%\s*$/, "") ?? null
    : context.title;
  const subject = context.candidateType === "theme_cluster" || context.action === "reshape"
    ? title ?? symbol
    : symbol ?? title;
  if (!subject) return null;
  if (context.currentWeight != null && context.targetWeight != null) {
    const current = `${(context.currentWeight * 100).toFixed(1)}%`;
    const target = `${(context.targetWeight * 100).toFixed(1)}%`;
    return Math.abs(context.currentWeight - context.targetWeight) < 0.0005
      ? `${subject} · ${target} held`
      : `${subject} · ${current} → ${target}`;
  }
  if (context.targetWeight != null) return `${subject} · ${(context.targetWeight * 100).toFixed(1)}% target`;
  if (context.currentWeight != null) return `${subject} · ${(context.currentWeight * 100).toFixed(1)}% today`;
  return subject;
}

export function decisionContextAppliesToSymbol(
  context: DecisionAssistantContext | null | undefined,
  symbol: string | null | undefined,
): boolean {
  if (!context) return false;
  const current = text(symbol, 16)?.toUpperCase() ?? null;
  if (!current) return true;
  if (context.symbol?.toUpperCase() === current) return true;
  return context.replacement?.candidateSymbols?.some((candidate) => candidate.toUpperCase() === current) === true;
}
