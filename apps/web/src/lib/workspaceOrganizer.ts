import type { ConvictionCoverage, EnrichedHolding, PortfolioRiskAnalyticsResponse, PortfolioXrayResponse } from "./types";
import type { TrueConcentration } from "./client";

export type WorkspaceUserState =
  | "concentrated_position"
  | "research_gap"
  | "portfolio_health"
  | "watch_mode"
  | "empty";

export type WorkspaceHealthMetricId =
  | "concentration"
  | "sector_coverage"
  | "valuation"
  | "beta"
  | "quality"
  | "risk";

export type WorkspacePlanStage = "lab" | "target" | "path" | "tracking" | "watch";
export type WorkspacePlanMode =
  | "fix_tax_data"
  | "choose_intentional_size"
  | "model_add"
  | "model_trim"
  | "whole_mix"
  | "save_watch";

export type WorkspacePriority<T extends string> = {
  id: T;
  priority: number;
  reason: string;
};

export type WorkspaceResearchCandidate = {
  symbol: string;
  priority: number;
  reason: string;
};

export type WorkspacePlanRead = {
  mode: WorkspacePlanMode;
  title: string;
  body: string;
  next: string;
  reason: string;
};

export type WorkspaceOrganization = {
  userState: WorkspaceUserState;
  primaryQuestion: string;
  primaryReason: string;
  portfolio: {
    healthMetrics: Array<WorkspacePriority<WorkspaceHealthMetricId>>;
    lead: WorkspacePriority<WorkspaceHealthMetricId>;
  };
  research: {
    candidates: WorkspaceResearchCandidate[];
    leadReason: string;
  };
  plan: WorkspacePlanRead;
};

export type WorkspaceOrganizerInput = {
  holdings?: EnrichedHolding[] | null;
  totalValue?: number | null;
  xray?: PortfolioXrayResponse | any | null;
  risk?: PortfolioRiskAnalyticsResponse | any | null;
  concentration?: TrueConcentration | any | null;
  coverage?: ConvictionCoverage | null;
  taxLotsBySymbol?: Record<string, { st: number; lt: number }> | null;
  plan?: {
    stage?: WorkspacePlanStage;
    hasTarget?: boolean;
    taxStatus?: string | null;
    targetSelected?: boolean;
    symbol?: string | null;
    currentWeight?: number | null;
    targetWeight?: number | null;
    changeWeight?: number | null;
    dataGaps?: string[];
    hasDecisionRecord?: boolean;
  } | null;
};

export function buildWorkspaceOrganization(input: WorkspaceOrganizerInput): WorkspaceOrganization {
  const holdings = input.holdings ?? [];
  const totalValue = finite(input.totalValue) ?? holdings.reduce((sum, holding) => sum + (finite(holding.mkt_value) ?? 0), 0);
  const top = largestHolding(holdings, totalValue);
  const concentration = normalizeConcentration(input.concentration, input.xray, top);
  const coverageRead = coverageSummary(input.coverage, holdings);
  const riskRead = portfolioRisk(input.risk, input.xray);
  const healthMetrics = healthMetricPriorities({
    concentration,
    xray: input.xray,
    risk: riskRead,
    coverage: coverageRead,
  });
  const researchCandidates = researchCandidatePriorities({
    holdings,
    totalValue,
    coverage: input.coverage,
    taxLotsBySymbol: input.taxLotsBySymbol,
    topSymbol: concentration.symbol,
  });
  const userState = classifyState({ holdings, concentration, coverage: coverageRead, risk: riskRead });
  const primary = primaryQuestionFor({ userState, concentration, coverage: coverageRead, risk: riskRead });
  const plan = planRead(input.plan, concentration, coverageRead);

  return {
    userState,
    primaryQuestion: primary.question,
    primaryReason: primary.reason,
    portfolio: {
      healthMetrics,
      lead: healthMetrics[0],
    },
    research: {
      candidates: researchCandidates,
      leadReason: researchCandidates[0]?.reason ?? "No portfolio-backed research priority is available yet.",
    },
    plan,
  };
}

export function rankByWorkspacePriority<T extends { id: string }>(
  items: T[],
  priorities: Array<WorkspacePriority<string>>,
): T[] {
  const rank = new Map(priorities.map((item, index) => [item.id, index]));
  return [...items].sort((a, b) => (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999));
}

export function researchReasonForSymbol(
  candidates: WorkspaceResearchCandidate[],
  symbol: string,
): string | null {
  const candidate = candidates.find((item) => item.symbol.toUpperCase() === symbol.toUpperCase());
  return candidate?.reason ?? null;
}

function healthMetricPriorities({
  concentration,
  xray,
  risk,
  coverage,
}: {
  concentration: NormalizedConcentration;
  xray: any;
  risk: NormalizedRisk;
  coverage: NormalizedCoverage;
}): Array<WorkspacePriority<WorkspaceHealthMetricId>> {
  const missingSectors = Array.isArray(xray?.missing_sectors) ? xray.missing_sectors.length : 0;
  const pe = finite(xray?.valuation?.pe);
  const benchmarkPe = finite(xray?.benchmarks?.pe_fwd) ?? 21.5;
  const pePremium = pe != null && benchmarkPe > 0 ? (pe - benchmarkPe) / benchmarkPe : 0;
  const qualityScore = finite(xray?.style?.quality_score);
  const roe = finite(xray?.quality?.roe);
  const weakQuality = (qualityScore != null && qualityScore < 45) || (roe != null && roe > 0 && roe < 10);
  const entries: Array<WorkspacePriority<WorkspaceHealthMetricId>> = [
    {
      id: "concentration",
      priority: concentration.weightPct >= 20 || concentration.hhi >= 1500 ? 100 : 62,
      reason: concentration.symbol
        ? `${concentration.symbol} is the largest exposure at ${formatPct(concentration.weightPct)}.`
        : concentration.hhi >= 1500
          ? "Effective concentration is the first portfolio constraint."
          : "Concentration is a baseline check before changing the mix.",
    },
    {
      id: "risk",
      priority: risk.elevated ? 92 : 58,
      reason: risk.reason,
    },
    {
      id: "sector_coverage",
      priority: missingSectors >= 3 ? 86 : 48,
      reason: missingSectors >= 3
        ? `${missingSectors} sectors are missing, so diversification is not as broad as it looks.`
        : "Sector coverage is healthy enough to sit behind the main decision.",
    },
    {
      id: "valuation",
      priority: Math.abs(pePremium) >= 0.2 ? 82 : 52,
      reason: pe != null
        ? `Portfolio valuation is ${pePremium >= 0 ? "above" : "below"} the market by ${formatPct(Math.abs(pePremium) * 100)}.`
        : "Valuation data is still filling in.",
    },
    {
      id: "quality",
      priority: weakQuality ? 80 : 50,
      reason: weakQuality
        ? "Quality reads weak enough to check before adding risk."
        : "Quality supports the read, but is not the main constraint.",
    },
    {
      id: "beta",
      priority: risk.beta != null && (risk.beta > 1.3 || risk.beta < 0.8) ? 78 : 46,
      reason: risk.beta != null
        ? `Measured beta is ${risk.beta.toFixed(2)}x, so market sensitivity belongs in the evidence layer.`
        : "Beta is unavailable, so other risk measures lead.",
    },
  ];
  if (coverage.moneyPct < 0.5 && entries[0]) {
    entries[0] = {
      ...entries[0],
      priority: Math.max(entries[0].priority, 88),
      reason: `${entries[0].reason} Research coverage is also incomplete.`,
    };
  }
  return entries.sort((a, b) => b.priority - a.priority);
}

function researchCandidatePriorities({
  holdings,
  totalValue,
  coverage,
  taxLotsBySymbol,
  topSymbol,
}: {
  holdings: EnrichedHolding[];
  totalValue: number;
  coverage?: ConvictionCoverage | null;
  taxLotsBySymbol?: Record<string, { st: number; lt: number }> | null;
  topSymbol?: string | null;
}): WorkspaceResearchCandidate[] {
  const coverageBySymbol = new Map((coverage?.holdings ?? []).map((item) => [item.symbol.toUpperCase(), item]));
  return holdings
    .filter((holding) => holding.symbol)
    .map((holding) => {
      const symbol = holding.symbol.toUpperCase();
      const weightPct = holdingWeightPct(holding, totalValue);
      const coverageItem = coverageBySymbol.get(symbol);
      const hasView = Boolean(coverageItem?.view?.stance || holding.analyst_view_raw || holding.analyst_action);
      const hasRead = Boolean(coverageItem?.read || holding.covered || holding.coverage_tier === "active_coverage");
      const dayMove = Math.abs(finite(holding.day_change_pct) ?? 0);
      const taxLots = taxLotsBySymbol?.[symbol];
      let priority = weightPct * 4;
      const reasons: string[] = [];
      if (symbol === topSymbol) {
        priority += 60;
        reasons.push(`${symbol} is the largest exposure`);
      }
      if (!hasView) {
        priority += 34;
        reasons.push("no current view is recorded");
      } else if (!hasRead) {
        priority += 18;
        reasons.push("the read should be refreshed");
      }
      if (dayMove >= 3) {
        priority += 12;
        reasons.push(`it moved ${formatPct(dayMove)} today`);
      }
      if (taxLots && (taxLots.st !== 0 || taxLots.lt !== 0)) {
        priority += 8;
        reasons.push("tax lots are available if this becomes a Plan decision");
      }
      if (!reasons.length) reasons.push(`${symbol} is ${formatPct(weightPct)} of the portfolio`);
      return {
        symbol,
        priority,
        reason: sentence(reasons),
      };
    })
    .sort((a, b) => b.priority - a.priority);
}

function planRead(
  plan: WorkspaceOrganizerInput["plan"],
  concentration: NormalizedConcentration,
  coverage: NormalizedCoverage,
): WorkspacePlanRead {
  const stage = plan?.stage ?? "lab";
  const symbol = plan?.symbol ?? concentration.symbol ?? "the largest position";
  const currentWeight = finite(plan?.currentWeight) != null ? normalizeWeightToPct(plan?.currentWeight) : concentration.weightPct;
  const targetWeight = finite(plan?.targetWeight) != null ? normalizeWeightToPct(plan?.targetWeight) : null;
  const changePct = finite(plan?.changeWeight) != null
    ? normalizeSignedWeightToPct(plan?.changeWeight)
    : targetWeight != null && Number.isFinite(currentWeight)
      ? targetWeight - currentWeight
      : 0;
  const weakTax = Boolean(plan?.taxStatus && plan.taxStatus !== "pass");

  if (stage === "tracking" || stage === "watch") {
    return {
      mode: "save_watch",
      title: "Turn the decision into a record Dawo can monitor.",
      body: `Save why ${symbol} is acceptable at this size, what would change your mind, and which data gaps should reopen the decision.`,
      next: "Next: write the revisit condition, then let Dawo watch for it.",
      reason: "The workspace has enough decision context; the durable product value is the watch record.",
    };
  }
  if (concentration.symbol && weakTax && changePct < -0.05) {
    return {
      mode: "fix_tax_data",
      title: `${symbol} is ${formatPct(currentWeight)} of this portfolio. Make the tax picture usable before choosing the route.`,
      body: "A trim decision can be directionally right and still have the wrong route if lots are missing or stale.",
      next: "Next: complete the tax-cost map, then compare the live impact of each target size.",
      reason: "Dawo is prioritizing lot visibility because this decision implies selling.",
    };
  }
  if (changePct > 0.05) {
    return {
      mode: "model_add",
      title: `You are testing an add to ${symbol}. Prove the whole portfolio can support it.`,
      body: `The question is no longer only whether ${symbol} is attractive. It is what funds the add, what related exposure rises, and whether the target mix still behaves well historically.`,
      next: "Next: use the mix lab to model the funding source, then save the target if the evidence still clears the bar.",
      reason: "Dawo switched to an add workflow because the target is above today's weight.",
    };
  }
  if (changePct < -0.05) {
    return {
      mode: "model_trim",
      title: `You are testing a trim in ${symbol}. Decide what should replace the weight before pricing the route.`,
      body: "The right route depends on the destination: de-risking, diversifying away, keeping growth exposure, cash, or a custom mix.",
      next: "Next: choose the intentional size and replacement intent, then price the route.",
      reason: "Dawo is organizing the Plan around a trim because the target is below today's weight.",
    };
  }
  if (concentration.symbol && concentration.weightPct >= 12) {
    return {
      mode: "choose_intentional_size",
      title: `${symbol} is ${formatPct(currentWeight)} of this portfolio. Decide how much of that is intentional.`,
      body: "Start from the actual exposure, then test keep, add, or trim against dollars, research support, related exposure, and tax cost.",
      next: "Next: choose the size you would be comfortable owning after this decision.",
      reason: "Dawo is starting with the largest position because it dominates the portfolio decision.",
    };
  }
  return {
    mode: "whole_mix",
    title: coverage.moneyPct < 0.5
      ? "Start by deciding which holdings deserve a current view."
      : "No single position dominates. Decide whether the whole mix still fits.",
    body: coverage.moneyPct < 0.5
      ? "The portfolio is not ready for a precise route until more dollars have an explicit research view."
      : "Use the mix lab when the decision is the portfolio shape rather than one company.",
    next: coverage.moneyPct < 0.5
      ? "Next: refresh the research candidates, then return to the target."
      : "Next: shape the target mix, or save a watch-only decision.",
    reason: coverage.moneyPct < 0.5
      ? "Dawo is prioritizing research coverage because too many dollars lack a current view."
      : "Dawo did not find one holding large enough to make this a single-name workflow.",
  };
}

function classifyState({
  holdings,
  concentration,
  coverage,
  risk,
}: {
  holdings: EnrichedHolding[];
  concentration: NormalizedConcentration;
  coverage: NormalizedCoverage;
  risk: NormalizedRisk;
}): WorkspaceUserState {
  if (!holdings.length) return "empty";
  if (concentration.weightPct >= 20 || concentration.hhi >= 1500) return "concentrated_position";
  if (coverage.moneyPct < 0.5) return "research_gap";
  if (risk.elevated) return "portfolio_health";
  return "watch_mode";
}

function primaryQuestionFor({
  userState,
  concentration,
  coverage,
  risk,
}: {
  userState: WorkspaceUserState;
  concentration: NormalizedConcentration;
  coverage: NormalizedCoverage;
  risk: NormalizedRisk;
}): { question: string; reason: string } {
  if (userState === "concentrated_position" && concentration.symbol) {
    return {
      question: `How much ${concentration.symbol} should this portfolio intentionally own?`,
      reason: `${concentration.symbol} is ${formatPct(concentration.weightPct)} of the portfolio.`,
    };
  }
  if (userState === "research_gap") {
    return {
      question: "Which holdings need a current view before the portfolio decision is trusted?",
      reason: `Only ${formatPct(coverage.moneyPct * 100)} of held dollars have explicit research coverage.`,
    };
  }
  if (userState === "portfolio_health") {
    return {
      question: "Is the portfolio still healthy enough for the risk it is taking?",
      reason: risk.reason,
    };
  }
  if (userState === "empty") {
    return {
      question: "What portfolio should Dawo analyze first?",
      reason: "No holdings are available yet.",
    };
  }
  return {
    question: "What would make this portfolio worth changing?",
    reason: "No single urgent constraint is dominating the workspace.",
  };
}

type NormalizedConcentration = {
  symbol: string | null;
  weightPct: number;
  hhi: number;
};

function normalizeConcentration(
  concentration: WorkspaceOrganizerInput["concentration"],
  xray: any,
  top: { symbol: string; weightPct: number } | null,
): NormalizedConcentration {
  const xrayConcentration = xray?.concentration ?? {};
  const lookThrough = xrayConcentration.look_through ?? {};
  const effectiveTop = Array.isArray(lookThrough.effective_top_holdings) ? lookThrough.effective_top_holdings[0] : null;
  const xrayMax = effectiveTop ?? xrayConcentration.max_single;
  const explicitWeight = firstFinite(
    concentration?.combined_weight,
    concentration?.broker_weight,
    concentration?.true_weight,
    xrayMax?.weight_pct,
    xrayMax?.weight,
  );
  const symbol = String(concentration?.symbol ?? xrayMax?.symbol ?? top?.symbol ?? "").toUpperCase() || null;
  return {
    symbol,
    weightPct: normalizeWeightToPct(explicitWeight) || top?.weightPct || 0,
    hhi: finite(lookThrough.effective_hhi) ?? finite(xrayConcentration.hhi) ?? 0,
  };
}

type NormalizedCoverage = {
  moneyPct: number;
};

function coverageSummary(coverage: ConvictionCoverage | null | undefined, holdings: EnrichedHolding[]): NormalizedCoverage {
  const explicit = finite(coverage?.coverage?.money_pct);
  if (explicit != null) {
    return { moneyPct: explicit > 1 ? explicit / 100 : explicit };
  }
  if (!holdings.length) return { moneyPct: 0 };
  const total = holdings.reduce((sum, holding) => sum + (finite(holding.mkt_value) ?? 0), 0);
  const covered = holdings.reduce((sum, holding) => {
    const hasView = Boolean(holding.covered || holding.coverage_tier === "active_coverage" || holding.analyst_view_raw || holding.analyst_action);
    return hasView ? sum + (finite(holding.mkt_value) ?? 0) : sum;
  }, 0);
  return { moneyPct: total > 0 ? covered / total : 0 };
}

type NormalizedRisk = {
  beta: number | null;
  elevated: boolean;
  reason: string;
};

function portfolioRisk(risk: any, xray: any): NormalizedRisk {
  const beta = firstFinite(risk?.portfolio_beta, xray?.risk_profile?.beta);
  const var95 = finite(risk?.portfolio_var_95);
  const vol = finite(xray?.risk_profile?.vol_1y);
  const drawdown = finite(xray?.risk_profile?.drawdown_1y);
  if (var95 != null && var95 > 0.05) {
    return { beta, elevated: true, reason: `Daily VaR is elevated at ${formatPct(var95 * 100)}.` };
  }
  if (vol != null && vol > 0.3) {
    return { beta, elevated: true, reason: `One-year volatility is elevated at ${formatPct(vol * 100)}.` };
  }
  if (drawdown != null && Math.abs(drawdown) > 0.25) {
    return { beta, elevated: true, reason: `Recent drawdown reached ${formatPct(Math.abs(drawdown) * 100)}.` };
  }
  if (beta != null && (beta > 1.3 || beta < 0.8)) {
    return { beta, elevated: true, reason: `Measured beta is ${beta.toFixed(2)}x, away from market-like exposure.` };
  }
  return { beta, elevated: false, reason: "Risk is not the leading constraint right now." };
}

function largestHolding(holdings: EnrichedHolding[], totalValue: number): { symbol: string; weightPct: number } | null {
  let best: { symbol: string; weightPct: number } | null = null;
  for (const holding of holdings) {
    const symbol = (holding.symbol || "").toUpperCase();
    if (!symbol) continue;
    const weightPct = holdingWeightPct(holding, totalValue);
    if (!best || weightPct > best.weightPct) best = { symbol, weightPct };
  }
  return best;
}

function holdingWeightPct(holding: EnrichedHolding, totalValue: number): number {
  const direct = finite(holding.current_weight);
  if (direct != null && direct > 0) return normalizeWeightToPct(direct);
  const value = finite(holding.mkt_value);
  return totalValue > 0 && value != null ? (value / totalValue) * 100 : 0;
}

function normalizeWeightToPct(value: unknown): number {
  const n = finite(value);
  if (n == null) return 0;
  return Math.abs(n) <= 1 ? n * 100 : n;
}

function normalizeSignedWeightToPct(value: unknown): number {
  const n = finite(value);
  if (n == null) return 0;
  return Math.abs(n) <= 1 ? n * 100 : n;
}

function firstFinite(...values: unknown[]): number | null {
  for (const value of values) {
    const n = finite(value);
    if (n != null) return n;
  }
  return null;
}

function finite(value: unknown): number | null {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function formatPct(value: number): string {
  if (!Number.isFinite(value)) return "0%";
  return `${value.toFixed(Math.abs(value) >= 10 ? 0 : 1)}%`;
}

function sentence(parts: string[]): string {
  if (parts.length === 0) return "";
  const [first, ...rest] = parts;
  return `${first.charAt(0).toUpperCase()}${first.slice(1)}${rest.length ? `; ${rest.join("; ")}` : ""}.`;
}
