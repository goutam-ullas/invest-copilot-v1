import type { ConvictionCoverage, EnrichedHolding, PortfolioRiskAnalyticsResponse, PortfolioXrayResponse } from "./types";
import type { TrueConcentration } from "./client";
import { fmtCurrencyCompact } from "./format";
import { makeRankedInsight, rankInsights, type RankedInsight } from "./insightPolicy";
import { fractionToPercentagePoints, percentagePoints } from "./weightUnits";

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

export type WorkspaceReadInsight = {
  label: string;
  value: string;
  detail: string;
  tone: "neutral" | "focus" | "good" | "warn" | "bad";
};

export type WorkspaceRead = {
  headline: string;
  summary: string;
  question: string;
  reason: string;
  next: string;
  insights: WorkspaceReadInsight[];
};

export type WorkspaceDecisionCandidateType =
  | "single_name"
  | "theme_cluster"
  | "research_gap"
  | "risk_driver"
  | "whole_mix";

export type WorkspaceDecisionCandidateAction =
  | "decide_size"
  | "review_cluster"
  | "refresh_read"
  | "check_risk"
  | "shape_mix";

export type WorkspaceDecisionTargetKind = "position" | "cluster" | "portfolio_mix" | "research";

export type WorkspaceDecisionRelationship = {
  basis: "classification" | "correlation" | "risk_model" | "none";
  averageCorrelation?: number | null;
  interpretation: string;
};

export type WorkspaceDecisionCandidate = {
  id: string;
  type: WorkspaceDecisionCandidateType;
  targetKind: WorkspaceDecisionTargetKind;
  action: WorkspaceDecisionCandidateAction;
  actionLabel: string;
  title: string;
  subtitle: string;
  symbols: string[];
  symbol?: string | null;
  weightPct?: number | null;
  largestPositionWeightPct?: number | null;
  dollarValue?: number | null;
  score: number;
  reason: string;
  evidence: WorkspaceReadInsight[];
  relationship?: WorkspaceDecisionRelationship;
  insight?: RankedInsight;
  default?: boolean;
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
  read: WorkspaceRead;
  portfolio: {
    healthMetrics: Array<WorkspacePriority<WorkspaceHealthMetricId>>;
    lead: WorkspacePriority<WorkspaceHealthMetricId>;
  };
  research: {
    candidates: WorkspaceResearchCandidate[];
    leadReason: string;
  };
  decisions: {
    candidates: WorkspaceDecisionCandidate[];
    leadReason: string;
  };
  plan: WorkspacePlanRead;
};

export type WorkspaceOrganizerInput = {
  holdings?: EnrichedHolding[] | null;
  totalValue?: number | null;
  currency?: string | null;
  locale?: string | null;
  xray?: PortfolioXrayResponse | any | null;
  risk?: PortfolioRiskAnalyticsResponse | any | null;
  concentration?: TrueConcentration | any | null;
  coverage?: ConvictionCoverage | null;
  taxLotsBySymbol?: Record<string, { st: number; lt: number; count?: number }> | null;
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
  const decisionCandidates = decisionCandidatePriorities({
    holdings,
    totalValue,
    currency: input.currency,
    locale: input.locale,
    xray: input.xray,
    risk: riskRead,
    rawRisk: input.risk,
    coverage: input.coverage,
    taxLotsBySymbol: input.taxLotsBySymbol,
    concentration,
    researchCandidates,
  });
  const userState = classifyState({ holdings, concentration, coverage: coverageRead, risk: riskRead });
  const primary = primaryQuestionFromDecision(
    decisionCandidates[0] ?? null,
    primaryQuestionFor({ userState, concentration, coverage: coverageRead, risk: riskRead }),
  );
  const read = workspaceReadFor({
    userState,
    concentration,
    coverage: coverageRead,
    risk: riskRead,
    researchCandidates,
    totalValue,
    currency: input.currency,
    locale: input.locale,
    plan: input.plan,
    decisionCandidates,
  });
  const plan = planRead(input.plan, concentration, coverageRead);

  return {
    userState,
    primaryQuestion: primary.question,
    primaryReason: primary.reason,
    read,
    portfolio: {
      healthMetrics,
      lead: healthMetrics[0],
    },
    research: {
      candidates: researchCandidates,
      leadReason: researchCandidates[0]?.reason ?? "No portfolio-backed research priority is available yet.",
    },
    decisions: {
      candidates: decisionCandidates,
      leadReason: decisionCandidates[0]?.reason ?? "No portfolio-backed decision priority is available yet.",
    },
    plan,
  };
}

function primaryQuestionFromDecision(
  candidate: WorkspaceDecisionCandidate | null,
  fallback: { question: string; reason: string },
): { question: string; reason: string } {
  if (!candidate?.insight || candidate.insight.score < 62) return fallback;
  if (candidate.type === "theme_cluster") {
    return {
      question: `How much related exposure should this portfolio own across ${candidate.symbols.slice(0, 3).join(", ")}?`,
      reason: candidate.insight.headline,
    };
  }
  if (candidate.type === "research_gap") {
    return {
      question: `What has to be true before a target for ${candidate.symbol ?? "this holding"} can be trusted?`,
      reason: candidate.insight.headline,
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      question: "Which holdings are actually driving the portfolio's risk?",
      reason: candidate.insight.headline,
    };
  }
  if (candidate.type === "whole_mix") {
    return {
      question: "What should the portfolio own instead of simply preserving today's weights?",
      reason: candidate.insight.headline,
    };
  }
  return {
    question: `What portfolio consequence makes ${candidate.symbol ?? "this holding"} worth changing?`,
    reason: candidate.insight.headline,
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
  taxLotsBySymbol?: Record<string, { st: number; lt: number; count?: number }> | null;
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

function decisionCandidatePriorities({
  holdings,
  totalValue,
  currency,
  locale,
  xray,
  risk,
  rawRisk,
  coverage,
  taxLotsBySymbol,
  concentration,
  researchCandidates,
}: {
  holdings: EnrichedHolding[];
  totalValue: number;
  currency?: string | null;
  locale?: string | null;
  xray: any;
  risk: NormalizedRisk;
  rawRisk: any;
  coverage?: ConvictionCoverage | null;
  taxLotsBySymbol?: Record<string, { st: number; lt: number; count?: number }> | null;
  concentration: NormalizedConcentration;
  researchCandidates: WorkspaceResearchCandidate[];
}): WorkspaceDecisionCandidate[] {
  if (!holdings.length) return [];
  const coverageBySymbol = new Map((coverage?.holdings ?? []).map((item) => [item.symbol.toUpperCase(), item]));
  const topHoldings = holdings
    .filter((holding) => holding.symbol)
    .map((holding) => {
      const symbol = holding.symbol.toUpperCase();
      return { holding, symbol, weightPct: holdingWeightPct(holding, totalValue) };
    })
    .sort((a, b) => b.weightPct - a.weightPct);

  const candidates: WorkspaceDecisionCandidate[] = [];
  const topSymbol = concentration.symbol ?? topHoldings[0]?.symbol ?? null;

  for (const { holding, symbol, weightPct } of topHoldings.slice(0, 6)) {
    if (weightPct < 2 && candidates.length >= 3) continue;
    const coverageItem = coverageBySymbol.get(symbol);
    const hasView = Boolean(coverageItem?.view?.stance || holding.analyst_view_raw || holding.analyst_action);
    const hasRead = Boolean(coverageItem?.read || holding.covered || holding.coverage_tier === "active_coverage");
    const dayMove = Math.abs(finite(holding.day_change_pct) ?? 0);
    const taxLots = taxLotsBySymbol?.[symbol];
    const taxAvailable = Boolean(
      taxLots && ((taxLots.count ?? 0) > 0 || taxLots.st !== 0 || taxLots.lt !== 0),
    );
    const score =
      weightPct * 4 +
      (symbol === topSymbol ? 65 : 0) +
      (!hasView ? 26 : !hasRead ? 12 : 0) +
      (taxAvailable ? 8 : 0) +
      (dayMove >= 3 ? 8 : 0);
    const evidence: WorkspaceReadInsight[] = [
      {
        label: "Portfolio weight",
        value: formatPct(weightPct),
        detail: `${symbol} is ${formatPct(weightPct)} of this portfolio.`,
        tone: weightPct >= 20 ? "focus" : weightPct >= 10 ? "warn" : "neutral",
      },
      {
        label: hasView ? "Your view" : "Dawo read",
        value: hasView ? "Saved" : hasRead ? "Available" : "Needed",
        detail: hasView
          ? "The position has the investor's own recorded view."
          : hasRead
            ? "Dawo has a current research read, but the investor has not recorded a view."
            : "Open a current Dawo read before treating the final decision as fully evidenced.",
        tone: hasView ? "good" : hasRead ? "warn" : "bad",
      },
    ];
    if (taxAvailable) {
      evidence.push({
        label: "Route data",
        value: "Lots visible",
        detail: "Tax lots are available if this becomes a route-pricing decision.",
        tone: "good",
      });
    } else if (symbol === topSymbol || weightPct >= 10) {
      evidence.push({
        label: "Route data",
        value: "Check lots",
        detail: "Lot visibility will matter if this decision implies selling.",
        tone: "warn",
      });
    }
    const missingView = !hasView ? " and no current view is recorded" : "";
    candidates.push({
      id: `single:${symbol}`,
      type: "single_name",
      targetKind: "position",
      action: "decide_size",
      actionLabel: "Decide size",
      title: `${symbol} · ${formatPct(weightPct)}`,
      subtitle: "Single-name decision",
      symbols: [symbol],
      symbol,
      weightPct,
      score,
      reason: symbol === topSymbol
        ? `${symbol} is the largest position${missingView}.`
        : `${symbol} is large enough to deserve an intentional-size decision${missingView}.`,
      evidence: evidence.slice(0, 3),
      default: symbol === topSymbol,
    });
  }

  const topResearchGap = researchCandidates.find((candidate) => {
    const covered = coverageBySymbol.get(candidate.symbol);
    const holding = topHoldings.find((item) => item.symbol === candidate.symbol);
    const hasView = Boolean(covered?.view?.stance || holding?.holding.analyst_view_raw || holding?.holding.analyst_action);
    return !hasView;
  });
  if (topResearchGap) {
    const holding = topHoldings.find((item) => item.symbol === topResearchGap.symbol);
    candidates.push({
      id: `research:${topResearchGap.symbol}`,
      type: "research_gap",
      targetKind: "research",
      action: "refresh_read",
      actionLabel: "Refresh read",
      title: `${topResearchGap.symbol} · needs a view`,
      subtitle: "Research gap",
      symbols: [topResearchGap.symbol],
      symbol: topResearchGap.symbol,
      weightPct: holding?.weightPct ?? null,
      score: topResearchGap.priority + 18,
      reason: topResearchGap.reason,
      evidence: [
        {
          label: "Held dollars",
          value: holding ? formatPct(holding.weightPct) : "Held",
          detail: "This is a held position, so the read affects the portfolio decision.",
          tone: "focus",
        },
        {
          label: "Research",
          value: "No view",
          detail: "Dawo should not treat the portfolio decision as settled without a current view.",
          tone: "bad",
        },
      ],
    });
  }

  const themeCandidate = themeClusterCandidate(xray, rawRisk, topHoldings);
  if (themeCandidate) candidates.push(themeCandidate);
  const correlationCandidate = correlationClusterCandidate(rawRisk, topHoldings, concentration.symbol);
  if (correlationCandidate) candidates.push(correlationCandidate);

  if (risk.elevated) {
    const riskSymbols = riskDriverSymbols(rawRisk, topHoldings, concentration.symbol);
    candidates.push({
      id: "risk:portfolio",
      type: "risk_driver",
      targetKind: "portfolio_mix",
      action: "check_risk",
      actionLabel: "Check risk",
      title: "Risk driver",
      subtitle: "Portfolio health decision",
      symbols: riskSymbols.length ? riskSymbols : topHoldings.slice(0, 3).map((item) => item.symbol),
      score: 74,
      reason: risk.reason,
      evidence: [
        {
          label: "Risk read",
          value: risk.beta != null ? `${risk.beta.toFixed(2)}x beta` : "Elevated",
          detail: risk.reason,
          tone: "warn",
        },
        riskSymbols.length > 0
          ? {
            label: "Names to inspect",
            value: riskSymbols.slice(0, 3).join(", "),
            detail: "These names are most relevant to the current risk read.",
            tone: "focus",
          }
          : {
            label: "Next step",
            value: "Check fit",
            detail: "Decide whether the current portfolio behavior is still intentional.",
            tone: "focus",
          },
      ],
    });
  }

  const topWeight = topHoldings[0]?.weightPct ?? 0;
  candidates.push({
    id: "mix:whole",
    type: "whole_mix",
    targetKind: "portfolio_mix",
    action: "shape_mix",
    actionLabel: "Shape mix",
    title: "Whole portfolio mix",
    subtitle: "Target decision",
    symbols: topHoldings.slice(0, 5).map((item) => item.symbol),
    largestPositionWeightPct: topWeight,
    score: topWeight < 12 ? 68 : 42,
    reason: topWeight < 12
      ? "No single holding dominates, so the target mix may be the real decision."
      : "Use this when the destination is the whole portfolio, not one name.",
    evidence: [
      {
        label: "Largest name",
        value: topHoldings[0] ? `${topHoldings[0].symbol} ${formatPct(topWeight)}` : "None",
        detail: topWeight < 12 ? "No single-name workflow clearly dominates." : "The mix decision sits behind the single-name decision.",
        tone: topWeight < 12 ? "good" : "neutral",
      },
      {
        label: "Target",
        value: "Choose a mix",
        detail: "A route cannot be priced until the destination is explicit.",
        tone: "warn",
      },
    ],
  });

  const ranked = rankInsights(
    dedupeDecisionCandidates(candidates).map((candidate) => {
      const insight = decisionCandidateInsight(candidate);
      const dollarValue = candidate.weightPct != null
        ? totalValue * (candidate.weightPct / 100)
        : candidate.type === "risk_driver" || candidate.type === "whole_mix"
          ? totalValue
          : null;
      const dollarEvidence: WorkspaceReadInsight | null = dollarValue != null && dollarValue > 0
        ? {
            label: candidate.type === "risk_driver" || candidate.type === "whole_mix"
              ? "Portfolio value"
              : candidate.type === "single_name" || candidate.type === "research_gap"
                ? "Position value"
                : "Capital affected",
            value: compactMoney(dollarValue, currency, locale),
            detail: candidate.weightPct != null
              ? `${compactMoney(dollarValue, currency, locale)} is tied to ${formatPct(candidate.weightPct)} of the current portfolio.`
              : "This decision affects the current portfolio as a whole.",
            tone: "focus" as const,
          }
        : null;
      const evidence = dollarEvidence
        ? [
            dollarEvidence,
            ...candidate.evidence.filter(
              (item) => item.label !== "Held dollars" && item.label !== "Portfolio weight",
            ),
          ].slice(0, 3)
        : candidate.evidence;
      return { ...candidate, dollarValue, evidence, score: insight.score, insight };
    }),
  );
  return ranked
    .slice(0, 5)
    .map((candidate, index) => ({ ...candidate, default: index === 0 || Boolean(candidate.default && index === 0) }));
}

function decisionCandidateInsight(candidate: WorkspaceDecisionCandidate): RankedInsight {
  const weight = candidate.weightPct ?? 0;
  const materiality = Math.min(1, weight / 35);
  const symbol = candidate.symbol ?? candidate.symbols[0] ?? "This holding";

  if (candidate.type === "theme_cluster") {
    const label = candidate.title.split("·")[0]?.trim() || "Related exposure";
    const correlation = candidate.relationship?.averageCorrelation;
    const measuredTogether = candidate.relationship?.basis === "correlation" && correlation != null && correlation >= 0.65;
    return makeRankedInsight({
      id: `portfolio:${candidate.id}`,
      headline: measuredTogether
        ? `${formatPct(weight)} of the portfolio has moved together across ${candidate.symbols.slice(0, 3).join(", ")} (${correlation.toFixed(2)} average correlation).`
        : `${formatPct(weight)} of the portfolio is classified as ${label} across ${candidate.symbols.slice(0, 3).join(", ")}.`,
      whyItMatters: measuredTogether
        ? "Changing one ticker may leave measured co-movement largely intact, so review the combined exposure before choosing a target."
        : "The shared classification is worth reviewing, but it does not prove the holdings move as one; inspect correlation and the company reads before acting.",
      context: candidate.reason,
      dimensions: {
        novelty: measuredTogether ? 0.9 : 0.48,
        materiality,
        decisionLeverage: measuredTogether ? 0.9 : 0.62,
        confidence: measuredTogether ? 0.86 : 0.9,
        obviousness: measuredTogether ? 0.08 : 0.38,
      },
    });
  }

  if (candidate.type === "research_gap") {
    return makeRankedInsight({
      id: `portfolio:${candidate.id}`,
      headline: `${formatPct(weight)} of the portfolio cannot yet be tested against a current view on ${symbol}.`,
      whyItMatters: "A target or route would be precise arithmetic built on an unresolved investment premise.",
      context: candidate.reason,
      dimensions: {
        novelty: 0.66,
        materiality,
        decisionLeverage: 0.83,
        confidence: 0.9,
        obviousness: 0.18,
      },
    });
  }

  if (candidate.type === "risk_driver") {
    return makeRankedInsight({
      id: `portfolio:${candidate.id}`,
      headline: candidate.reason,
      whyItMatters: candidate.symbols.length > 1
        ? `${candidate.symbols.slice(0, 3).join(", ")} are the names most likely to determine whether the portfolio's measured risk is intentional.`
        : "The portfolio's behavior, rather than one isolated holding, is the decision that needs testing.",
      dimensions: {
        novelty: 0.78,
        materiality: 0.82,
        decisionLeverage: 0.86,
        confidence: 0.7,
        obviousness: 0.08,
      },
    });
  }

  if (candidate.type === "whole_mix") {
    const largestPositionWeight = candidate.largestPositionWeightPct ?? 0;
    const hasNoDominantPosition = largestPositionWeight < 12;
    return makeRankedInsight({
      id: `portfolio:${candidate.id}`,
      headline: hasNoDominantPosition
        ? "No single holding explains the portfolio decision; the destination mix does."
        : "A single-name target is incomplete until the released capital has a destination.",
      whyItMatters: "The mix determines which risk is actually removed, retained, or recreated elsewhere.",
      context: candidate.reason,
      dimensions: {
        novelty: hasNoDominantPosition ? 0.76 : 0.25,
        materiality: hasNoDominantPosition ? 0.76 : 0.62,
        decisionLeverage: hasNoDominantPosition ? 0.9 : 0.65,
        confidence: 0.84,
        obviousness: hasNoDominantPosition ? 0.12 : 0.6,
      },
    });
  }

  const shockContribution = weight * 0.3;
  const hasResearchGap = candidate.evidence.some((item) => item.label === "Research" && item.tone !== "good");
  const hasRouteGap = candidate.evidence.some((item) => item.label === "Route data" && item.tone !== "good");
  const blockers = [hasResearchGap ? "current research" : null, hasRouteGap ? "lot data" : null].filter(Boolean);
  return makeRankedInsight({
    id: `portfolio:${candidate.id}`,
    headline: blockers.length
      ? `${symbol} can move the portfolio materially, but ${blockers.join(" and ")} still limit the decision.`
      : `A 30% move in ${symbol} changes the portfolio by about ${formatPct(shockContribution)}.`,
    whyItMatters: blockers.length
      ? "Choosing a precise target before those inputs are resolved would create false confidence."
      : "Use that portfolio-level consequence, not the holding weight alone, to decide whether the size is intentional.",
    context: `${symbol} is ${formatPct(weight)} of the portfolio.`,
    dimensions: {
      novelty: blockers.length ? 0.56 : 0.34,
      materiality,
      decisionLeverage: blockers.length ? 0.78 : 0.64,
      confidence: 0.94,
      obviousness: blockers.length ? 0.28 : 0.62,
    },
  });
}

function themeClusterCandidate(
  xray: any,
  rawRisk: any,
  topHoldings: Array<{ holding: EnrichedHolding; symbol: string; weightPct: number }>,
): WorkspaceDecisionCandidate | null {
  const themes = xray?.xray?.theme_weights ?? xray?.theme_weights ?? [];
  if (!Array.isArray(themes) || themes.length === 0) return null;
  const theme = [...themes]
    .filter((entry) => Array.isArray(entry?.top_holdings) && entry.top_holdings.length >= 2)
    .sort((a, b) => (finite(b?.weight_pct) ?? 0) - (finite(a?.weight_pct) ?? 0))[0];
  const rawWeight = finite(theme?.weight_pct ?? theme?.weight);
  const weightPct = rawWeight == null ? 0 : (percentagePoints(rawWeight) ?? 0);
  if (!theme || weightPct < 15) return null;
  const symbols = (theme.top_holdings ?? [])
    .map((symbol: string) => symbol.toUpperCase())
    .filter(Boolean)
    .slice(0, 5);
  const heldSymbols = new Set(topHoldings.map((item) => item.symbol));
  const heldInCluster = symbols.filter((symbol: string) => heldSymbols.has(symbol));
  if (heldInCluster.length < 2) return null;
  const rawLabel = String(theme.theme ?? theme.label ?? "Related exposure");
  const label = rawLabel.toLowerCase() === "high growth" ? "Growth style" : rawLabel;
  const pairCorrelations: number[] = [];
  heldInCluster.forEach((left: string, index: number) => {
    const row = matrixRow(rawRisk?.correlation_matrix, left);
    heldInCluster.slice(index + 1).forEach((right: string) => {
      const correlation = finite(row?.[right] ?? row?.[right.toLowerCase()]);
      if (correlation != null) pairCorrelations.push(correlation);
    });
  });
  const averageCorrelation = pairCorrelations.length
    ? pairCorrelations.reduce((sum, value) => sum + value, 0) / pairCorrelations.length
    : null;
  const relationshipDetail = averageCorrelation == null
    ? "Correlation data is unavailable, so this is a classification signal only."
    : averageCorrelation >= 0.65
      ? `Average measured correlation is ${averageCorrelation.toFixed(2)} across the classified names.`
      : `Average measured correlation is ${averageCorrelation.toFixed(2)}; the names share a style label but have not moved as one.`;
  return {
    id: `cluster:${label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "theme"}`,
    type: "theme_cluster",
    targetKind: "cluster",
    action: "review_cluster",
    actionLabel: "Review cluster",
    title: `${label} · ${formatPct(weightPct)}`,
    subtitle: "Related-exposure decision",
    symbols: heldInCluster,
    weightPct,
    score: weightPct * 2.8 + heldInCluster.length * 8,
    reason: `${heldInCluster.slice(0, 3).join(", ")} share the ${label} classification. ${relationshipDetail}`,
    relationship: {
      basis: "classification",
      averageCorrelation,
      interpretation: relationshipDetail,
    },
    evidence: [
      {
        label: "Theme weight",
        value: formatPct(weightPct),
        detail: `Dawo classifies ${formatPct(weightPct)} under ${label}; this is not itself proof of co-movement.`,
        tone: weightPct >= 25 ? "warn" : "focus",
      },
      {
        label: "Measured relationship",
        value: averageCorrelation == null ? "Not available" : `${averageCorrelation.toFixed(2)} avg corr`,
        detail: relationshipDetail,
        tone: averageCorrelation != null && averageCorrelation >= 0.65 ? "warn" : "neutral",
      },
    ],
  };
}

function correlationClusterCandidate(
  rawRisk: any,
  topHoldings: Array<{ holding: EnrichedHolding; symbol: string; weightPct: number }>,
  focusSymbol?: string | null,
): WorkspaceDecisionCandidate | null {
  const held = new Map(topHoldings.map((item) => [item.symbol, item]));
  const base = (focusSymbol ?? topHoldings[0]?.symbol ?? "").toUpperCase();
  if (!base || !held.has(base)) return maxPairCorrelationCandidate(rawRisk, topHoldings);
  const row = matrixRow(rawRisk?.correlation_matrix, base);
  if (!row) return maxPairCorrelationCandidate(rawRisk, topHoldings);
  const related = Object.entries(row)
    .map(([symbol, value]) => {
      const ticker = symbol.toUpperCase();
      const holding = held.get(ticker);
      const correlation = finite(value);
      if (!holding || ticker === base || correlation == null || correlation < 0.65 || holding.weightPct < 1) return null;
      return { ...holding, correlation };
    })
    .filter((item): item is { holding: EnrichedHolding; symbol: string; weightPct: number; correlation: number } => Boolean(item))
    .sort((a, b) => (b.correlation * b.weightPct) - (a.correlation * a.weightPct))
    .slice(0, 4);
  if (!related.length) return null;
  const symbols = [base, ...related.map((item) => item.symbol)];
  const clusterWeight = symbols.reduce((sum, symbol) => sum + (held.get(symbol)?.weightPct ?? 0), 0);
  if (clusterWeight < 15) return null;
  const avgCorrelation = related.reduce((sum, item) => sum + item.correlation, 0) / related.length;
  return {
    id: `cluster:correlation:${base}`,
    type: "theme_cluster",
    targetKind: "cluster",
    action: "review_cluster",
    actionLabel: "Review cluster",
    title: `${base} cluster · ${formatPct(clusterWeight)}`,
    subtitle: "Related-exposure decision",
    symbols,
    symbol: base,
    weightPct: clusterWeight,
    score: clusterWeight * 2.6 + avgCorrelation * 18,
    reason: `${base} moves closely with ${related.slice(0, 3).map((item) => item.symbol).join(", ")}.`,
    relationship: {
      basis: "correlation",
      averageCorrelation: avgCorrelation,
      interpretation: `Average measured correlation is ${avgCorrelation.toFixed(2)} across the selected names.`,
    },
    evidence: [
      {
        label: "Cluster weight",
        value: formatPct(clusterWeight),
        detail: "This adds the selected holding plus highly correlated held names.",
        tone: clusterWeight >= 25 ? "warn" : "focus",
      },
      {
        label: "Correlation",
        value: `${avgCorrelation.toFixed(2)} avg`,
        detail: "Average correlation among the related names in this cluster.",
        tone: avgCorrelation >= 0.8 ? "warn" : "focus",
      },
    ],
  };
}

function maxPairCorrelationCandidate(
  rawRisk: any,
  topHoldings: Array<{ holding: EnrichedHolding; symbol: string; weightPct: number }>,
): WorkspaceDecisionCandidate | null {
  const pair = rawRisk?.max_correlated_pair;
  const symbols: string[] = Array.isArray(pair?.pair)
    ? pair.pair.map((symbol: string) => symbol.toUpperCase())
    : [];
  const correlation = finite(pair?.correlation);
  if (symbols.length !== 2 || correlation == null || correlation < 0.7) return null;
  const held = new Map(topHoldings.map((item) => [item.symbol, item]));
  if (!held.has(symbols[0]) || !held.has(symbols[1])) return null;
  const clusterWeight = symbols.reduce((sum, symbol) => sum + (held.get(symbol)?.weightPct ?? 0), 0);
  if (clusterWeight < 10) return null;
  return {
    id: `cluster:correlation:${symbols.join("-")}`,
    type: "theme_cluster",
    targetKind: "cluster",
    action: "review_cluster",
    actionLabel: "Review cluster",
    title: `${symbols.join(" + ")} · ${formatPct(clusterWeight)}`,
    subtitle: "Related-exposure decision",
    symbols,
    weightPct: clusterWeight,
    score: clusterWeight * 2.4 + correlation * 18,
    reason: `${symbols[0]} and ${symbols[1]} are the most correlated pair Dawo sees.`,
    relationship: {
      basis: "correlation",
      averageCorrelation: correlation,
      interpretation: `Measured pair correlation is ${correlation.toFixed(2)}.`,
    },
    evidence: [
      {
        label: "Pair weight",
        value: formatPct(clusterWeight),
        detail: "Combined portfolio weight of the correlated pair.",
        tone: "focus",
      },
      {
        label: "Correlation",
        value: correlation.toFixed(2),
        detail: "Measured correlation from the risk engine.",
        tone: correlation >= 0.8 ? "warn" : "focus",
      },
    ],
  };
}

function riskDriverSymbols(
  rawRisk: any,
  topHoldings: Array<{ holding: EnrichedHolding; symbol: string; weightPct: number }>,
  focusSymbol?: string | null,
): string[] {
  const correlated = correlationClusterCandidate(rawRisk, topHoldings, focusSymbol);
  if (correlated?.symbols.length) return correlated.symbols.slice(0, 4);
  const pair = rawRisk?.max_correlated_pair;
  if (Array.isArray(pair?.pair)) {
    return (pair.pair.map((symbol: string) => symbol.toUpperCase()) as string[]).slice(0, 2);
  }
  return [];
}

function matrixRow(matrix: any, symbol: string): Record<string, unknown> | null {
  if (!matrix || !symbol) return null;
  const key = Object.keys(matrix).find((candidate) => candidate.toUpperCase() === symbol.toUpperCase());
  const row = key ? matrix[key] : null;
  return row && typeof row === "object" ? row : null;
}

function dedupeDecisionCandidates(candidates: WorkspaceDecisionCandidate[]): WorkspaceDecisionCandidate[] {
  const seen = new Set<string>();
  const result: WorkspaceDecisionCandidate[] = [];
  for (const candidate of candidates) {
    const key = candidate.id;
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(candidate);
  }
  return result;
}

function planRead(
  plan: WorkspaceOrganizerInput["plan"],
  concentration: NormalizedConcentration,
  coverage: NormalizedCoverage,
): WorkspacePlanRead {
  const stage = plan?.stage ?? "lab";
  const symbol = plan?.symbol ?? concentration.symbol ?? "the largest position";
  const currentWeight = finite(plan?.currentWeight) != null ? (fractionToPercentagePoints(plan?.currentWeight) ?? 0) : concentration.weightPct;
  const targetWeight = finite(plan?.targetWeight) != null ? fractionToPercentagePoints(plan?.targetWeight) : null;
  const changePct = finite(plan?.changeWeight) != null
    ? (fractionToPercentagePoints(plan?.changeWeight) ?? 0)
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

function workspaceReadFor({
  userState,
  concentration,
  coverage,
  risk,
  researchCandidates,
  totalValue,
  currency,
  locale,
  plan,
  decisionCandidates,
}: {
  userState: WorkspaceUserState;
  concentration: NormalizedConcentration;
  coverage: NormalizedCoverage;
  risk: NormalizedRisk;
  researchCandidates: WorkspaceResearchCandidate[];
  totalValue: number;
  currency?: string | null;
  locale?: string | null;
  plan?: WorkspaceOrganizerInput["plan"];
  decisionCandidates: WorkspaceDecisionCandidate[];
}): WorkspaceRead {
  const leadDecision = decisionCandidates[0] ?? null;
  const primary = primaryQuestionFromDecision(
    leadDecision,
    primaryQuestionFor({ userState, concentration, coverage, risk }),
  );
  const topCandidate = researchCandidates[0];
  const portfolioValue = totalValue > 0 ? compactMoney(totalValue, currency, locale) : "portfolio";
  const planSymbol = plan?.symbol ?? concentration.symbol ?? "the largest position";
  const planCurrentWeight = finite(plan?.currentWeight) != null ? (fractionToPercentagePoints(plan?.currentWeight) ?? 0) : concentration.weightPct;
  const planTargetWeight = finite(plan?.targetWeight) != null ? fractionToPercentagePoints(plan?.targetWeight) : null;
  const planChangePct = finite(plan?.changeWeight) != null
    ? (fractionToPercentagePoints(plan?.changeWeight) ?? 0)
    : planTargetWeight != null
      ? planTargetWeight - planCurrentWeight
      : 0;
  const concentrationValue = concentration.symbol
    ? `${concentration.symbol} ${formatPct(concentration.weightPct)}`
    : "No dominant name";
  const baseInsights: WorkspaceReadInsight[] = [
    {
      label: "Largest exposure",
      value: concentrationValue,
      detail: concentration.symbol
        ? "This is the first place Dawo checks because it can dominate the outcome."
        : "No single holding is large enough to lead the workspace by itself.",
      tone: concentration.weightPct >= 20 ? "focus" : concentration.weightPct >= 12 ? "warn" : "neutral",
    },
    {
      label: "Research coverage",
      value: `${formatPct(coverage.moneyPct * 100)} of dollars`,
      detail: coverage.moneyPct >= 0.75
        ? "Enough held dollars have a current read to support a portfolio decision."
        : "More of the portfolio needs a current read before the decision is fully trusted.",
      tone: coverage.moneyPct >= 0.75 ? "good" : coverage.moneyPct >= 0.5 ? "warn" : "bad",
    },
  ];

  if (plan?.targetSelected && planTargetWeight != null && Math.abs(planChangePct) > 0.05) {
    const adding = planChangePct > 0;
    const dollars = totalValue > 0 ? compactMoney(Math.abs(planChangePct / 100) * totalValue, currency, locale) : null;
    return {
      headline: adding
        ? `You are testing a larger ${planSymbol} position.`
        : `You are testing a smaller ${planSymbol} position.`,
      summary: adding
        ? `Dawo is treating this as a funding and conviction question: what pays for the add, which related exposure rises, and whether the research still clears the bar at ${formatPct(planTargetWeight)}.`
        : `Dawo is treating this as a destination question: what replaces the ${dollars ? `${dollars} of ` : ""}exposure, what tax cost follows, and whether the portfolio is healthier at ${formatPct(planTargetWeight)}.`,
      question: adding
        ? `Should ${planSymbol} become larger than ${formatPct(planCurrentWeight)} of this portfolio?`
        : `Should ${planSymbol} come down from ${formatPct(planCurrentWeight)} to ${formatPct(planTargetWeight)}?`,
      reason: `${planSymbol} would move by ${formatSignedPct(planChangePct)} of the portfolio under the current target.`,
      next: adding
        ? "Choose the funding source in the target mix, then check whether the read still justifies the larger size."
        : "Choose what replaces the exposure, then price the route so tax and timing are part of the decision.",
      insights: [
        {
          label: adding ? "Add being tested" : "Trim being tested",
          value: formatSignedPct(planChangePct),
          detail: dollars ? `Rough portfolio dollars affected: ${dollars}.` : "The target changes the position size enough to drive the workflow.",
          tone: "focus",
        },
        {
          label: "Target size",
          value: `${planSymbol} ${formatPct(planTargetWeight)}`,
          detail: `Current size is ${formatPct(planCurrentWeight)}.`,
          tone: adding ? "warn" : "focus",
        },
        ...baseInsights.slice(1, 2),
      ],
    };
  }

  if (userState === "empty") {
    return {
      headline: "Start with a portfolio Dawo can organize.",
      summary: "Once holdings are connected or imported, Dawo can decide whether the workspace should lead with exposure, research, route pricing, or watch conditions.",
      question: primary.question,
      reason: primary.reason,
      next: "Import or connect holdings, then Dawo will build the first workspace read.",
      insights: [
        {
          label: "Portfolio",
          value: "Not connected",
          detail: "The system needs holdings before it can rank metrics or research candidates.",
          tone: "warn",
        },
      ],
    };
  }

  if (userState === "concentrated_position" && concentration.symbol) {
    return {
      headline: leadDecision?.insight?.headline ?? `${concentration.symbol} is the organizing question.`,
      summary: leadDecision?.insight?.whyItMatters ?? `Dawo is treating this as a ${portfolioValue} decision about intentional size, evidence support, replacement exposure, and route cost rather than a generic portfolio review.`,
      question: primary.question,
      reason: primary.reason,
      next: leadDecision?.type === "theme_cluster"
        ? "Review the grouped exposure first, then test whether changing one name actually changes the portfolio bet."
        : `Use Decisions to test keep, add, or trim scenarios for ${concentration.symbol}, then save the rule Dawo should watch.`,
      insights: [
        ...(leadDecision?.insight ? [{
          label: "Decision-changing finding",
          value: leadDecision.title,
          detail: leadDecision.insight.headline,
          tone: "focus" as const,
        }] : baseInsights.slice(0, 1)),
        baseInsights[1],
        {
          label: "Next research name",
          value: topCandidate?.symbol ?? concentration.symbol,
          detail: topCandidate?.reason ?? "The largest exposure should have the freshest read before the route is priced.",
          tone: "focus",
        },
      ],
    };
  }

  if (userState === "research_gap") {
    return {
      headline: "The workspace should close research gaps first.",
      summary: "Dawo is holding back from a precise route until more of the portfolio has a current view. The research order should start with the dollars that can change the portfolio decision.",
      question: primary.question,
      reason: primary.reason,
      next: topCandidate
        ? `Start with ${topCandidate.symbol}, then return to Plan once the major holdings have a current read.`
        : "Start with the largest holdings, then return to Plan when the read is current.",
      insights: [
        ...baseInsights,
        {
          label: "First candidate",
          value: topCandidate?.symbol ?? "No candidate",
          detail: topCandidate?.reason ?? "No portfolio-backed research priority is available yet.",
          tone: topCandidate ? "focus" : "neutral",
        },
      ],
    };
  }

  if (userState === "portfolio_health") {
    return {
      headline: "Risk is leading the workspace right now.",
      summary: "The next useful work is not picking another name. It is understanding whether the current portfolio behavior still fits the user’s intended risk.",
      question: primary.question,
      reason: primary.reason,
      next: "Review the leading health metric, then use Plan only if the portfolio needs a new destination.",
      insights: [
        ...baseInsights,
        {
          label: "Risk read",
          value: risk.beta != null ? `${risk.beta.toFixed(2)}x beta` : "Elevated",
          detail: risk.reason,
          tone: "warn",
        },
      ],
    };
  }

  return {
    headline: "Nothing is forcing a trade yet.",
    summary: "Dawo is organizing the workspace around monitoring: what would make the portfolio worth changing, and which evidence should reopen the decision.",
    question: primary.question,
    reason: primary.reason,
    next: "Save a watch condition if the current mix is acceptable; otherwise use Plan to define the change explicitly.",
    insights: [
      ...baseInsights,
      {
        label: "Workspace mode",
        value: "Watch",
        detail: "No single constraint is strong enough to dominate the workspace.",
        tone: "good",
      },
    ],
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
  const explicitFraction = firstFinite(
    concentration?.combined_weight,
    concentration?.broker_weight,
    concentration?.true_weight,
  );
  const xrayWeightPct = firstFinite(xrayMax?.weight_pct, xrayMax?.weight);
  const symbol = String(concentration?.symbol ?? xrayMax?.symbol ?? top?.symbol ?? "").toUpperCase() || null;
  const weightPct = explicitFraction != null
    ? fractionToPercentagePoints(explicitFraction)
    : xrayWeightPct != null
      ? percentagePoints(xrayWeightPct)
      : top?.weightPct;
  return {
    symbol,
    weightPct: weightPct ?? 0,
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
  if (direct != null && direct > 0) return percentagePoints(direct) ?? 0;
  const value = finite(holding.mkt_value);
  return totalValue > 0 && value != null ? (value / totalValue) * 100 : 0;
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

function formatSignedPct(value: number): string {
  if (!Number.isFinite(value)) return "0%";
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatPct(value)}`;
}

function compactMoney(value: number, currency?: string | null, locale?: string | null): string {
  return fmtCurrencyCompact(value, currency || "USD", locale || "en-US");
}

function sentence(parts: string[]): string {
  if (parts.length === 0) return "";
  const [first, ...rest] = parts;
  return `${first.charAt(0).toUpperCase()}${first.slice(1)}${rest.length ? `; ${rest.join("; ")}` : ""}.`;
}
