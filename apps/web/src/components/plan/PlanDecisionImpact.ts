import type {
  PositionSeed,
  TaxCostMap,
  TaxCostMapFrontierPoint,
  TrueConcentration,
} from "@/lib/client";
import type {
  ConvictionCoverage,
  EnrichedHolding,
  PortfolioRiskAnalyticsResponse,
  PortfolioXrayResponse,
} from "@/lib/types";
import { percentagePointsToFraction } from "@/lib/weightUnits";

export type ReplacementMode = "de_risk" | "diversify" | "keep_growth" | "cash" | "custom_mix";

export const REPLACEMENT_CHOICES: Array<{ key: ReplacementMode; label: string; body: string }> = [
  {
    key: "de_risk",
    label: "Reduce single-name risk",
    body: "Default to the current portfolio shape after the name comes down.",
  },
  {
    key: "diversify",
    label: "Diversify away",
    body: "Avoid replacing the sale with holdings driven by the same theme.",
  },
  {
    key: "keep_growth",
    label: "Keep growth exposure",
    body: "Keep some upside profile, but watch correlated exposure.",
  },
  {
    key: "cash",
    label: "Raise cash",
    body: "Lower market exposure while preserving optionality.",
  },
  {
    key: "custom_mix",
    label: "Build a custom mix",
    body: "Use the asset-mix lab when the destination itself is the decision.",
  },
];

export type DecisionEvidenceRead = {
  label: string;
  detail: string;
  tone: "good" | "warn" | "bad" | "neutral";
  driverId?: string | null;
  driverLabel?: string | null;
  priceNeeds?: number | null;
  priceNeedsStatus?: "usable" | "outside_model_range" | "unavailable";
  trend?: number | null;
  lastPrint?: number | null;
  state?: string | null;
  hasUserView: boolean;
};

export type HiddenExposureRead = {
  themeWeight: number | null;
  themeLabel: string | null;
  themeTopHoldings: string[];
  correlatedWeight: number | null;
  correlatedNames: Array<{ symbol: string; weight: number; correlation: number }>;
  sectorWeight: number | null;
  sectorLabel: string | null;
};

export type ReplacementCandidate = {
  symbol: string;
  weight: number | null;
  value: number | null;
  support: string;
  reason: string;
};

export type ReplacementScenario = {
  mode: ReplacementMode;
  label: string;
  summary: string;
  tone: "good" | "warn" | "neutral";
  afterThemeWeight: number | null;
  afterCorrelatedWeight: number | null;
  afterCashWeight: number | null;
  afterEquityWeight: number | null;
  avoid: string[];
  candidates: ReplacementCandidate[];
  evidenceBackedDollars: number | null;
};

export type PlanDecisionImpact = {
  symbol: string | null;
  currency: string;
  currentWeight: number | null;
  targetWeight: number | null;
  targetSelected: boolean;
  changeWeight: number | null;
  movedWeight: number | null;
  addWeight: number | null;
  portfolioValue: number | null;
  dollarsKept: number | null;
  dollarsReduced: number | null;
  dollarsAdded: number | null;
  drawdownBefore: number | null;
  drawdownAfter: number | null;
  taxPoint: TaxCostMapFrontierPoint | null;
  taxCoverage: number | null;
  evidence: DecisionEvidenceRead;
  hidden: HiddenExposureRead;
  replacement: {
    mode: ReplacementMode;
    label: string;
    read: string;
    tone: "good" | "warn" | "neutral";
    scenario: ReplacementScenario | null;
  };
  replacementScenarios: ReplacementScenario[];
  dataGaps: string[];
};

function firstFinite(...values: Array<number | null | undefined>): number | null {
  for (const value of values) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
  }
  return null;
}

function pctText(value: number | null | undefined, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

function holdingWeight(holding: EnrichedHolding, totalValue: number | null): number | null {
  const stated = percentagePointsToFraction(holding.current_weight);
  if (stated != null) return stated;
  if (totalValue && holding.mkt_value != null) return holding.mkt_value / totalValue;
  return null;
}

function inferPortfolioValue({
  concentration,
  taxMap,
  seed,
  holdings,
}: {
  concentration: TrueConcentration | null;
  taxMap: TaxCostMap | null;
  seed: PositionSeed | null;
  holdings: EnrichedHolding[] | null;
}): number | null {
  const currentWeight = firstFinite(
    taxMap?.current_weight,
    concentration?.combined_weight,
    concentration?.broker_weight,
  );
  if (taxMap?.current_value != null && currentWeight && currentWeight > 0) {
    return taxMap.current_value / currentWeight;
  }
  if (seed?.total_value) return seed.total_value;
  const sum = holdings?.reduce((total, holding) => total + Number(holding.mkt_value ?? 0), 0) ?? 0;
  return sum > 0 ? sum : null;
}

function nearestTaxPoint(map: TaxCostMap | null, targetWeight: number | null): TaxCostMapFrontierPoint | null {
  if (!map || targetWeight == null || !map.frontier?.length) return null;
  return [...map.frontier].sort((a, b) => Math.abs(a.to_weight - targetWeight) - Math.abs(b.to_weight - targetWeight))[0] ?? null;
}

function matchSymbol<T extends { symbol?: string | null }>(rows: T[] | undefined, symbol: string | null): T | null {
  if (!symbol) return null;
  const wanted = symbol.toUpperCase();
  return rows?.find((row) => String(row.symbol ?? "").toUpperCase() === wanted) ?? null;
}

function plainLanguageEvidence(text: string): string {
  return text
    .replace(/price-needed bars/gi, "growth levels the current price requires")
    .replace(/price-needed bar/gi, "growth level the current price requires");
}

function evidenceRead(coverage: ConvictionCoverage | null, symbol: string | null): DecisionEvidenceRead {
  const row = matchSymbol(coverage?.holdings, symbol);
  const rests = row?.rests_on as any;
  const view = row?.view;
  const state = rests?.state ?? rests?.your_state ?? null;
  const driverId = rests?.driver_id ?? null;
  const driver = rests?.label ?? null;
  const bar = typeof rests?.bar === "number" ? rests.bar : null;
  const trend = typeof rests?.trend === "number" ? rests.trend : null;
  const lastPrint = typeof rests?.last_print === "number" ? rests.last_print : null;
  const priceNeedsStatus = bar == null
    ? "unavailable" as const
    : Math.abs(bar) > 1
      ? "outside_model_range" as const
      : "usable" as const;

  if (view?.stance) {
    return {
      label: `Your ${String(view.stance).toUpperCase()} view is on file`,
      detail: view.revisit ? `Saved view includes a revisit condition: ${plainLanguageEvidence(view.revisit)}` : "The remaining size should still match the view you recorded.",
      tone: "good",
      driverId,
      driverLabel: driver,
      priceNeeds: bar,
      priceNeedsStatus,
      trend,
      lastPrint,
      state,
      hasUserView: true,
    };
  }

  if (priceNeedsStatus === "outside_model_range") {
    return {
      label: "Single-driver model range exceeded",
      detail: driver
        ? `${driver} cannot be isolated into a defensible requirement at today's price. Treat the computed level as a model stress, not a forecast or hurdle.`
        : "The current price cannot be reduced to a defensible single-driver requirement.",
      tone: "warn",
      driverId,
      driverLabel: driver,
      priceNeeds: bar,
      priceNeedsStatus,
      trend,
      lastPrint,
      state,
      hasUserView: false,
    };
  }

  if (state === "cleared" || state === "above") {
    return {
      label: "Latest read clears the bar",
      detail: driver ? `${driver} is above what the price needs on the latest mapped read.` : "The latest mapped read supports the holding.",
      tone: "good",
      driverId,
      driverLabel: driver,
      priceNeeds: bar,
      priceNeedsStatus,
      trend,
      lastPrint,
      state,
      hasUserView: false,
    };
  }

  if (state === "below") {
    return {
      label: "The read does not yet clear the bar",
      detail: driver ? `${driver} is below what the price appears to need. Keeping a large size needs a stronger reason.` : "The current read is below the required bar.",
      tone: "bad",
      driverId,
      driverLabel: driver,
      priceNeeds: bar,
      priceNeedsStatus,
      trend,
      lastPrint,
      state,
      hasUserView: false,
    };
  }

  if (row?.structure || row?.read || rests) {
    return {
      label: "Read available, decision not recorded",
      detail: driver ? `${driver} is the driver to inspect before deciding the final size.` : "There is research context, but no user-authored decision yet.",
      tone: "warn",
      driverId,
      driverLabel: driver,
      priceNeeds: bar,
      priceNeedsStatus,
      trend,
      lastPrint,
      state,
      hasUserView: false,
    };
  }

  return {
    label: "No current read attached here",
    detail: "Open the Research tab for this holding before making the final saved decision.",
    tone: "neutral",
    hasUserView: false,
  };
}

function evidenceSupportFor(coverage: ConvictionCoverage | null, symbol: string): { support: string; cleared: boolean; hasView: boolean } {
  const row = matchSymbol(coverage?.holdings, symbol);
  const rests = row?.rests_on as any;
  const view = row?.view;
  const state = rests?.state ?? rests?.your_state ?? null;
  if (view?.stance) {
    return { support: `view: ${String(view.stance).toUpperCase()}`, cleared: true, hasView: true };
  }
  if (state === "cleared" || state === "above") {
    return { support: "clears bar", cleared: true, hasView: false };
  }
  if (state === "below") {
    return { support: "below bar", cleared: false, hasView: false };
  }
  if (row?.structure || row?.read || rests) {
    return { support: "read available", cleared: false, hasView: false };
  }
  return { support: "no read", cleared: false, hasView: false };
}

function matrixRowFor(
  matrix: PortfolioRiskAnalyticsResponse["correlation_matrix"] | null | undefined,
  symbol: string | null,
): Record<string, number | null> | null {
  if (!matrix || !symbol) return null;
  const wanted = symbol.toUpperCase();
  const key = Object.keys(matrix).find((candidate) => candidate.toUpperCase() === wanted);
  return key ? matrix[key] : null;
}

function hiddenExposureRead({
  symbol,
  xray,
  risk,
  holdings,
  portfolioValue,
}: {
  symbol: string | null;
  xray: PortfolioXrayResponse | null;
  risk: PortfolioRiskAnalyticsResponse | null;
  holdings: EnrichedHolding[] | null;
  portfolioValue: number | null;
}): HiddenExposureRead {
  const wanted = symbol?.toUpperCase() ?? null;
  const themes = xray?.xray?.theme_weights ?? [];
  const theme = wanted
    ? themes.find((entry) => entry.top_holdings?.some((holding) => holding.toUpperCase() === wanted))
    : null;
  const sector = wanted ? matchSymbol(holdings ?? [], wanted)?.sector ?? null : null;
  const sectorWeight = sector && holdings
    ? holdings.reduce((total, holding) => {
      if (holding.sector !== sector) return total;
      return total + (holdingWeight(holding, portfolioValue) ?? 0);
    }, 0)
    : null;
  const row = matrixRowFor(risk?.correlation_matrix, wanted);
  const correlatedNames = row && holdings
    ? holdings
      .map((holding) => {
        const ticker = holding.symbol.toUpperCase();
        const corrKey = Object.keys(row).find((candidate) => candidate.toUpperCase() === ticker);
        const correlation = corrKey ? row[corrKey] : null;
        const weight = holdingWeight(holding, portfolioValue);
        return correlation != null && weight != null && ticker !== wanted && correlation >= 0.65
          ? { symbol: ticker, weight, correlation }
          : null;
      })
      .filter((entry): entry is { symbol: string; weight: number; correlation: number } => Boolean(entry))
      .sort((a, b) => b.weight - a.weight)
    : [];

  return {
    themeWeight: percentagePointsToFraction(theme?.weight_pct),
    themeLabel: theme?.theme ?? null,
    themeTopHoldings: theme?.top_holdings ?? [],
    correlatedWeight: correlatedNames.length ? correlatedNames.reduce((sum, entry) => sum + entry.weight, 0) : null,
    correlatedNames,
    sectorWeight: sectorWeight != null && sectorWeight > 0 ? sectorWeight : null,
    sectorLabel: sector,
  };
}

function assetWeight(seed: PositionSeed | null, matcher: (key: string) => boolean): number | null {
  if (!seed?.weights) return null;
  const value = Object.entries(seed.weights).reduce((sum, [key, weight]) => matcher(key) ? sum + weight : sum, 0);
  return value > 0 ? value : null;
}

function cashWeight(seed: PositionSeed | null): number | null {
  return assetWeight(seed, (key) => key.toLowerCase().includes("cash") || key.toLowerCase().includes("bill"));
}

function equityWeight(seed: PositionSeed | null): number | null {
  return assetWeight(seed, (key) => key.toLowerCase().includes("equity") || key.toLowerCase() === "stock");
}

function clampWeight(value: number | null | undefined): number | null {
  if (value == null || !Number.isFinite(value)) return null;
  return Math.max(0, Math.min(1, value));
}

function makeAvoidList(symbol: string | null, hidden: HiddenExposureRead): string[] {
  const names = [
    symbol ?? null,
    ...hidden.themeTopHoldings,
    ...hidden.correlatedNames.map((entry) => entry.symbol),
  ]
    .filter((value): value is string => Boolean(value))
    .map((value) => value.toUpperCase());
  return [...new Set(names)].slice(0, 8);
}

function replacementCandidates({
  mode,
  symbol,
  holdings,
  coverage,
  hidden,
  portfolioValue,
}: {
  mode: ReplacementMode;
  symbol: string | null;
  holdings: EnrichedHolding[] | null;
  coverage: ConvictionCoverage | null;
  hidden: HiddenExposureRead;
  portfolioValue: number | null;
}): ReplacementCandidate[] {
  if (!holdings?.length) return [];
  const avoid = new Set(makeAvoidList(symbol, hidden));
  const correlated = new Set(hidden.correlatedNames.map((entry) => entry.symbol.toUpperCase()));
  const growthWords = ["growth", "software", "semiconductor", "technology", "internet", "interactive media", "communication"];

  return holdings
    .map((holding) => {
      const ticker = holding.symbol.toUpperCase();
      if (ticker === symbol?.toUpperCase()) return null;
      const weight = holdingWeight(holding, portfolioValue);
      const support = evidenceSupportFor(coverage, ticker);
      const inAvoid = avoid.has(ticker);
      const sector = `${holding.sector ?? ""} ${holding.industry ?? ""}`.toLowerCase();
      const looksGrowth = growthWords.some((word) => sector.includes(word)) || (holding.upside_pct ?? 0) > 0.08;

      if (mode === "diversify" && (inAvoid || correlated.has(ticker))) return null;
      if (mode === "keep_growth" && (!looksGrowth || correlated.has(ticker))) return null;
      if (mode === "cash" || mode === "custom_mix") return null;
      if (!support.cleared && !support.hasView) return null;

      return {
        symbol: ticker,
        weight,
        value: holding.mkt_value ?? (portfolioValue != null && weight != null ? portfolioValue * weight : null),
        support: support.support,
        reason: mode === "keep_growth"
          ? "growth-like, but not in the high-correlation cluster"
          : mode === "diversify"
            ? "outside the avoid cluster and already has evidence support"
            : "evidence-supported current holding outside the largest name",
      };
    })
    .filter((entry): entry is ReplacementCandidate => Boolean(entry))
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0))
    .slice(0, 5);
}

function replacementScenario({
  mode,
  symbol,
  hidden,
  movedWeight,
  seed,
  holdings,
  coverage,
  portfolioValue,
}: {
  mode: ReplacementMode;
  symbol: string | null;
  hidden: HiddenExposureRead;
  movedWeight: number | null;
  seed: PositionSeed | null;
  holdings: EnrichedHolding[] | null;
  coverage: ConvictionCoverage | null;
  portfolioValue: number | null;
}): ReplacementScenario {
  const choice = REPLACEMENT_CHOICES.find((item) => item.key === mode) ?? REPLACEMENT_CHOICES[0];
  const moved = movedWeight ?? 0;
  const avoid = mode === "diversify" || mode === "keep_growth" ? makeAvoidList(symbol, hidden) : [];
  const candidates = replacementCandidates({ mode, symbol, holdings, coverage, hidden, portfolioValue });
  const currentCash = cashWeight(seed);
  const currentEquity = equityWeight(seed);
  const themeWeight = hidden.themeWeight;
  const correlatedWeight = hidden.correlatedWeight;
  const candidateDollars = candidates.reduce((sum, candidate) => sum + (candidate.value ?? 0), 0);

  if (mode === "diversify") {
    return {
      mode,
      label: choice.label,
      tone: "good" as const,
      summary: hidden.themeWeight
        ? `Avoid the ${hidden.themeLabel ?? "same"} cluster; same-theme exposure can fall toward ${pctText(clampWeight(hidden.themeWeight - moved))}.`
        : "Avoid the correlated cluster and use evidence-backed holdings outside it.",
      afterThemeWeight: clampWeight(themeWeight != null ? themeWeight - moved : null),
      afterCorrelatedWeight: correlatedWeight,
      afterCashWeight: currentCash,
      afterEquityWeight: currentEquity,
      avoid,
      candidates,
      evidenceBackedDollars: candidateDollars || null,
    };
  }
  if (mode === "keep_growth") {
    return {
      mode,
      label: choice.label,
      tone: hidden.correlatedWeight ? "warn" as const : "neutral" as const,
      summary: hidden.correlatedWeight
        ? `Keep upside profile, but do not add to the ${pctText(hidden.correlatedWeight)} high-correlation cluster.`
        : "Keep growth profile while checking that the replacement is not the same bet in different clothes.",
      afterThemeWeight: clampWeight(themeWeight != null ? themeWeight - moved * 0.5 : null),
      afterCorrelatedWeight: correlatedWeight,
      afterCashWeight: currentCash,
      afterEquityWeight: currentEquity,
      avoid,
      candidates,
      evidenceBackedDollars: candidateDollars || null,
    };
  }
  if (mode === "cash") {
    return {
      mode,
      label: choice.label,
      tone: "neutral" as const,
      summary: movedWeight && movedWeight > 0
        ? `Cash removes the sold exposure from market risk; cash rises toward ${pctText(clampWeight((currentCash ?? 0) + moved))}.`
        : "Cash is only relevant once you choose a reduction from today.",
      afterThemeWeight: clampWeight(themeWeight != null ? themeWeight - moved : null),
      afterCorrelatedWeight: correlatedWeight,
      afterCashWeight: clampWeight((currentCash ?? 0) + moved),
      afterEquityWeight: clampWeight(currentEquity != null ? currentEquity - moved : null),
      avoid: [],
      candidates: [],
      evidenceBackedDollars: null,
    };
  }
  if (mode === "custom_mix") {
    return {
      mode,
      label: choice.label,
      tone: "neutral" as const,
      summary: "Use the mix lab to define the replacement; the target is no longer just a single-name limit.",
      afterThemeWeight: null,
      afterCorrelatedWeight: null,
      afterCashWeight: currentCash,
      afterEquityWeight: currentEquity,
      avoid: makeAvoidList(symbol, hidden),
      candidates: [],
      evidenceBackedDollars: null,
    };
  }
  return {
    mode,
    label: choice.label,
    tone: "good" as const,
    summary: themeWeight != null
      ? `Keep the current asset-class shape; same-theme exposure may only fall to about ${pctText(clampWeight(themeWeight - moved * (1 - themeWeight)))}.`
      : "Keep the current asset-class shape after the largest name comes down.",
    afterThemeWeight: clampWeight(themeWeight != null ? themeWeight - moved * (1 - themeWeight) : null),
    afterCorrelatedWeight: clampWeight(correlatedWeight != null ? correlatedWeight + moved * correlatedWeight : null),
    afterCashWeight: currentCash,
    afterEquityWeight: currentEquity,
    avoid: [],
    candidates,
    evidenceBackedDollars: candidateDollars || null,
  };
}

function replacementRead(mode: ReplacementMode, scenario: ReplacementScenario | null) {
  const choice = REPLACEMENT_CHOICES.find((item) => item.key === mode) ?? REPLACEMENT_CHOICES[0];
  return {
    mode,
    label: choice.label,
    tone: scenario?.tone ?? "neutral",
    read: scenario?.summary ?? choice.body,
    scenario,
  };
}

export function buildPlanDecisionImpact({
  concentration,
  targetWeight,
  targetSelected,
  taxMap,
  seed,
  xray,
  risk,
  holdings,
  coverage,
  replacementMode,
  currency,
  taxRequired = true,
}: {
  concentration: TrueConcentration | null;
  targetWeight: number | null;
  targetSelected: boolean;
  taxMap: TaxCostMap | null;
  seed: PositionSeed | null;
  xray: PortfolioXrayResponse | null;
  risk: PortfolioRiskAnalyticsResponse | null;
  holdings: EnrichedHolding[] | null;
  coverage: ConvictionCoverage | null;
  replacementMode: ReplacementMode;
  currency: string;
  taxRequired?: boolean;
}): PlanDecisionImpact {
  const symbol = concentration?.symbol ?? taxMap?.symbol ?? null;
  const currentWeight = firstFinite(concentration?.combined_weight, concentration?.broker_weight, taxMap?.current_weight);
  const effectiveTarget = targetWeight ?? currentWeight;
  const changeWeight = currentWeight != null && effectiveTarget != null ? effectiveTarget - currentWeight : null;
  const movedWeight = changeWeight != null ? Math.max(0, -changeWeight) : null;
  const addWeight = changeWeight != null ? Math.max(0, changeWeight) : null;
  const portfolioValue = inferPortfolioValue({ concentration, taxMap, seed, holdings });
  const taxPoint = movedWeight != null && movedWeight > 0.0005 ? nearestTaxPoint(taxMap, effectiveTarget) : null;
  const hidden = hiddenExposureRead({ symbol, xray, risk, holdings, portfolioValue });
  const replacementScenarios = REPLACEMENT_CHOICES.map((choice) => replacementScenario({
    mode: choice.key,
    symbol,
    hidden,
    movedWeight,
    seed,
    holdings,
    coverage,
    portfolioValue,
  }));
  const selectedScenario = replacementScenarios.find((scenario) => scenario.mode === replacementMode) ?? null;
  const dataGaps: string[] = [];
  if (taxRequired && !taxMap) dataGaps.push("the tax estimate is not ready");
  if (!xray?.xray) dataGaps.push("related holdings have not been mapped");
  if (!risk?.available) dataGaps.push("co-movement history is unavailable");
  if (!coverage?.holdings?.length) dataGaps.push("no current Dawo read is attached");

  return {
    symbol,
    currency: taxMap?.currency ?? currency,
    currentWeight,
    targetWeight: effectiveTarget,
    targetSelected,
    changeWeight,
    movedWeight,
    addWeight,
    portfolioValue,
    dollarsKept: portfolioValue != null && effectiveTarget != null ? portfolioValue * effectiveTarget : null,
    dollarsReduced: portfolioValue != null && movedWeight != null ? portfolioValue * movedWeight : null,
    dollarsAdded: portfolioValue != null && addWeight != null ? portfolioValue * addWeight : null,
    drawdownBefore: currentWeight != null ? currentWeight * -0.3 : null,
    drawdownAfter: effectiveTarget != null ? effectiveTarget * -0.3 : null,
    taxPoint,
    taxCoverage: taxMap?.data_quality?.lot_coverage ?? null,
    evidence: evidenceRead(coverage, symbol),
    hidden,
    replacement: replacementRead(replacementMode, selectedScenario),
    replacementScenarios,
    dataGaps,
  };
}
