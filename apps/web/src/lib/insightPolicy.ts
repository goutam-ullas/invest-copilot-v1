export type InsightDimensions = {
  novelty: number;
  materiality: number;
  decisionLeverage: number;
  confidence: number;
  obviousness?: number;
};

export type InsightConfidence = "strong" | "partial" | "directional";

export type RankedInsight = {
  id: string;
  headline: string;
  whyItMatters: string;
  context?: string;
  score: number;
  confidence: InsightConfidence;
  dimensions: InsightDimensions;
};

export type ThresholdFreshness = {
  status: "current" | "stale" | "unknown";
  saved: number | null;
  current: number | null;
  delta: number | null;
};

function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

export function scoreInsight(dimensions: InsightDimensions): number {
  const novelty = clamp01(dimensions.novelty);
  const materiality = clamp01(dimensions.materiality);
  const decisionLeverage = clamp01(dimensions.decisionLeverage);
  const confidence = clamp01(dimensions.confidence);
  const obviousness = clamp01(dimensions.obviousness ?? 0);
  const raw = (
    novelty * 0.31
    + materiality * 0.29
    + decisionLeverage * 0.25
    + confidence * 0.15
    - obviousness * 0.24
  ) * 100;
  return Math.round(Math.max(0, Math.min(100, raw)));
}

export function confidenceLabel(confidence: number): InsightConfidence {
  const value = clamp01(confidence);
  if (value >= 0.8) return "strong";
  if (value >= 0.55) return "partial";
  return "directional";
}

export function makeRankedInsight({
  id,
  headline,
  whyItMatters,
  context,
  dimensions,
}: Omit<RankedInsight, "score" | "confidence">): RankedInsight {
  return {
    id,
    headline,
    whyItMatters,
    context,
    score: scoreInsight(dimensions),
    confidence: confidenceLabel(dimensions.confidence),
    dimensions,
  };
}

export function rankInsights<T extends { insight: RankedInsight }>(items: T[]): T[] {
  return [...items].sort((a, b) => b.insight.score - a.insight.score);
}

export function compareThresholdFreshness({
  saved,
  current,
  absoluteTolerance = 0.05,
  relativeTolerance = 0.25,
}: {
  saved: number | null | undefined;
  current: number | null | undefined;
  absoluteTolerance?: number;
  relativeTolerance?: number;
}): ThresholdFreshness {
  if (saved == null || current == null || !Number.isFinite(saved) || !Number.isFinite(current)) {
    return { status: "unknown", saved: saved ?? null, current: current ?? null, delta: null };
  }
  const delta = Math.abs(saved - current);
  const tolerance = Math.max(absoluteTolerance, Math.abs(current) * relativeTolerance);
  return {
    status: delta > tolerance ? "stale" : "current",
    saved,
    current,
    delta,
  };
}

export function extractPercentThreshold(text: string | null | undefined): number | null {
  if (!text) return null;
  const match = text.match(/(?:fires|trigger(?:s|ed)?|bar)\s*(?:at|>=|<=|>|<|=|:)\s*([+-]?\d+(?:\.\d+)?)\s*%/i);
  if (!match) return null;
  const value = Number(match[1]);
  return Number.isFinite(value) ? value / 100 : null;
}

export function formatInsightPercent(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}
