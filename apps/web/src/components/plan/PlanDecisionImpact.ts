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
    body: "Use the asset-mix lab only when the replacement itself is the decision.",
  },
];

export type DecisionEvidenceRead = {
  label: string;
  detail: string;
  tone: "good" | "warn" | "bad" | "neutral";
  driverLabel?: string | null;
  priceNeeds?: number | null;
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

export type PlanDecisionImpact = {
  symbol: string | null;
  currency: string;
  currentWeight: number | null;
  targetWeight: number | null;
  targetSelected: boolean;
  movedWeight: number | null;
  portfolioValue: number | null;
  dollarsKept: number | null;
  dollarsReduced: number | null;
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
  };
  dataGaps: string[];
};

function firstFinite(...values: Array<number | null | undefined>): number | null {
  for (const value of values) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
  }
  return null;
}

function asFraction(value: number | null | undefined): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return Math.abs(value) > 1.5 ? value / 100 : value;
}

function pctText(value: number | null | undefined, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

function holdingWeight(holding: EnrichedHolding, totalValue: number | null): number | null {
  const stated = asFraction(holding.current_weight);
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

function evidenceRead(coverage: ConvictionCoverage | null, symbol: string | null): DecisionEvidenceRead {
  const row = matchSymbol(coverage?.holdings, symbol);
  const rests = row?.rests_on as any;
  const view = row?.view;
  const state = rests?.state ?? rests?.your_state ?? null;
  const driver = rests?.label ?? null;
  const bar = typeof rests?.bar === "number" ? rests.bar : null;
  const trend = typeof rests?.trend === "number" ? rests.trend : null;
  const lastPrint = typeof rests?.last_print === "number" ? rests.last_print : null;

  if (view?.stance) {
    return {
      label: `Your ${String(view.stance).toUpperCase()} view is on file`,
      detail: view.revisit ? `Saved view includes a revisit condition: ${view.revisit}` : "The remaining size should still match the view you recorded.",
      tone: "good",
      driverLabel: driver,
      priceNeeds: bar,
      trend,
      lastPrint,
      state,
      hasUserView: true,
    };
  }

  if (state === "cleared" || state === "above") {
    return {
      label: "Latest read clears the bar",
      detail: driver ? `${driver} is above what the price needs on the latest mapped read.` : "The latest mapped read supports the holding.",
      tone: "good",
      driverLabel: driver,
      priceNeeds: bar,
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
      driverLabel: driver,
      priceNeeds: bar,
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
      driverLabel: driver,
      priceNeeds: bar,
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
    themeWeight: asFraction(theme?.weight_pct),
    themeLabel: theme?.theme ?? null,
    themeTopHoldings: theme?.top_holdings ?? [],
    correlatedWeight: correlatedNames.length ? correlatedNames.reduce((sum, entry) => sum + entry.weight, 0) : null,
    correlatedNames,
    sectorWeight: sectorWeight != null && sectorWeight > 0 ? sectorWeight : null,
    sectorLabel: sector,
  };
}

function replacementRead(mode: ReplacementMode, hidden: HiddenExposureRead, movedWeight: number | null) {
  const choice = REPLACEMENT_CHOICES.find((item) => item.key === mode) ?? REPLACEMENT_CHOICES[0];
  if (mode === "diversify") {
    return {
      mode,
      label: choice.label,
      tone: "good" as const,
      read: hidden.themeWeight
        ? `Use replacements outside ${hidden.themeLabel ?? "the same theme"} so the underlying bet falls, not just the ticker weight.`
        : "Use replacements that do not share the same driver as the largest position.",
    };
  }
  if (mode === "keep_growth") {
    return {
      mode,
      label: choice.label,
      tone: hidden.correlatedWeight ? "warn" as const : "neutral" as const,
      read: hidden.correlatedWeight
        ? `There is already ${pctText(hidden.correlatedWeight)} in holdings moving closely with this name. Growth replacements should be checked against that cluster.`
        : "Growth can stay in the plan, but Dawo should check whether the replacement recreates the same bet.",
    };
  }
  if (mode === "cash") {
    return {
      mode,
      label: choice.label,
      tone: "neutral" as const,
      read: movedWeight && movedWeight > 0
        ? `Cash would remove ${pctText(movedWeight)} of portfolio exposure from this name while preserving optionality.`
        : "Cash is only relevant once you choose a reduction from today.",
    };
  }
  if (mode === "custom_mix") {
    return {
      mode,
      label: choice.label,
      tone: "neutral" as const,
      read: "Use the mix lab to define the replacement; the target is no longer just a single-name limit.",
    };
  }
  return {
    mode,
    label: choice.label,
    tone: "good" as const,
    read: "The route will price bringing the largest name down first while preserving the current asset-class shape.",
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
}): PlanDecisionImpact {
  const symbol = concentration?.symbol ?? taxMap?.symbol ?? null;
  const currentWeight = firstFinite(concentration?.combined_weight, concentration?.broker_weight, taxMap?.current_weight);
  const effectiveTarget = targetWeight ?? currentWeight;
  const movedWeight = currentWeight != null && effectiveTarget != null ? Math.max(0, currentWeight - effectiveTarget) : null;
  const portfolioValue = inferPortfolioValue({ concentration, taxMap, seed, holdings });
  const taxPoint = nearestTaxPoint(taxMap, effectiveTarget);
  const hidden = hiddenExposureRead({ symbol, xray, risk, holdings, portfolioValue });
  const dataGaps: string[] = [];
  if (!taxMap) dataGaps.push("tax-cost map");
  if (!xray?.xray) dataGaps.push("theme and sector x-ray");
  if (!risk?.available) dataGaps.push("correlation analytics");
  if (!coverage?.holdings?.length) dataGaps.push("research coverage");

  return {
    symbol,
    currency: taxMap?.currency ?? currency,
    currentWeight,
    targetWeight: effectiveTarget,
    targetSelected,
    movedWeight,
    portfolioValue,
    dollarsKept: portfolioValue != null && effectiveTarget != null ? portfolioValue * effectiveTarget : null,
    dollarsReduced: portfolioValue != null && movedWeight != null ? portfolioValue * movedWeight : null,
    drawdownBefore: currentWeight != null ? currentWeight * -0.3 : null,
    drawdownAfter: effectiveTarget != null ? effectiveTarget * -0.3 : null,
    taxPoint,
    taxCoverage: taxMap?.data_quality?.lot_coverage ?? null,
    evidence: evidenceRead(coverage, symbol),
    hidden,
    replacement: replacementRead(replacementMode, hidden, movedWeight),
    dataGaps,
  };
}
