import { describe, expect, it } from "vitest";
import {
  compareThresholdFreshness,
  extractPercentThreshold,
  makeRankedInsight,
  rankInsights,
  scoreInsight,
} from "@/lib/insightPolicy";
import { buildWorkspaceOrganization } from "@/lib/workspaceOrganizer";

describe("insight policy", () => {
  it("demotes obvious restatements even when confidence is high", () => {
    const obvious = scoreInsight({
      novelty: 0.2,
      materiality: 0.8,
      decisionLeverage: 0.4,
      confidence: 1,
      obviousness: 0.9,
    });
    const synthesized = scoreInsight({
      novelty: 0.9,
      materiality: 0.8,
      decisionLeverage: 0.9,
      confidence: 0.75,
      obviousness: 0.05,
    });

    expect(synthesized).toBeGreaterThan(obvious + 35);
  });

  it("ranks by information value rather than input order", () => {
    const low = makeRankedInsight({
      id: "weight",
      headline: "META is 26% of the portfolio.",
      whyItMatters: "It is the largest holding.",
      dimensions: { novelty: 0.15, materiality: 0.8, decisionLeverage: 0.4, confidence: 1, obviousness: 0.95 },
    });
    const high = makeRankedInsight({
      id: "cluster",
      headline: "Three holdings recreate the same 42% growth bet.",
      whyItMatters: "Trimming one name may not remove the exposure.",
      dimensions: { novelty: 0.95, materiality: 0.95, decisionLeverage: 0.95, confidence: 0.8, obviousness: 0 },
    });

    expect(rankInsights([{ insight: low }, { insight: high }])[0]?.insight.id).toBe("cluster");
  });

  it("flags a saved monitor when its threshold no longer matches the current bar", () => {
    const saved = extractPercentThreshold("holding: 14%; fires >= 78.9%");
    const result = compareThresholdFreshness({ saved, current: 0.328 });

    expect(saved).toBeCloseTo(0.789);
    expect(result.status).toBe("stale");
  });

  it("keeps a monitor current inside the materiality tolerance", () => {
    expect(compareThresholdFreshness({ saved: 0.35, current: 0.328 }).status).toBe("current");
  });
});

describe("workspace decision ranking", () => {
  it("does not turn a sub-1% holding into a 97% concentration", () => {
    const organization = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [
        { symbol: "AAPL", current_weight: 40, mkt_value: 40_000 },
        { symbol: "MSFT", current_weight: 30, mkt_value: 30_000 },
        { symbol: "RBLX", current_weight: 0.97, mkt_value: 970 },
      ] as any,
    });

    expect(organization.decisions.candidates[0]?.symbol).toBe("AAPL");
    expect(organization.decisions.candidates[0]?.weightPct).toBe(40);
    expect(organization.decisions.candidates.find((candidate) => candidate.symbol === "RBLX")?.weightPct).toBeCloseTo(0.97);
    expect(organization.read.headline).not.toContain("RBLX 97%");
  });

  it("keeps X-ray percentage points and transition fractions in their declared units", () => {
    const fromXray = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [{ symbol: "RBLX", current_weight: 0.9, mkt_value: 900 }] as any,
      xray: { concentration: { max_single: { symbol: "RBLX", weight: 0.9 } } },
    });
    const fromTransition = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [{ symbol: "RBLX", current_weight: 0.97, mkt_value: 970 }] as any,
      concentration: { symbol: "RBLX", combined_weight: 0.0097 },
    });

    expect(fromXray.read.insights.find((insight) => insight.label === "Largest exposure")?.value).toBe("RBLX 0.9%");
    expect(fromTransition.read.insights.find((insight) => insight.label === "Largest exposure")?.value).toBe("RBLX 1.0%");
  });

  it("does not promote a sub-1% theme into a portfolio-level decision", () => {
    const organization = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [
        { symbol: "AAPL", current_weight: 60, mkt_value: 60_000 },
        { symbol: "MSFT", current_weight: 39.1, mkt_value: 39_100 },
        { symbol: "RBLX", current_weight: 0.9, mkt_value: 900 },
      ] as any,
      xray: {
        theme_weights: [
          { theme: "Gaming", weight_pct: 0.9, top_holdings: ["RBLX", "MSFT"] },
        ],
      },
    });

    expect(organization.decisions.candidates.some((candidate) => candidate.type === "theme_cluster")).toBe(false);
  });

  it("keeps style classification separate from measured co-movement", () => {
    const organization = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [
        { symbol: "META", mkt_value: 26_000 },
        { symbol: "TSM", mkt_value: 18_000 },
        { symbol: "MSFT", mkt_value: 15_000 },
        { symbol: "NVDA", mkt_value: 9_000 },
      ] as any,
      xray: {
        xray: {
          theme_weights: [
            { theme: "High Growth", weight_pct: 42, top_holdings: ["TSM", "MSFT", "NVDA"] },
          ],
        },
      },
      coverage: {
        holdings: ["META", "TSM", "MSFT", "NVDA"].map((symbol) => ({ symbol, view: { stance: "hold" }, read: {} })),
      } as any,
    });

    const cluster = organization.decisions.candidates.find((candidate) => candidate.type === "theme_cluster");
    expect(cluster?.targetKind).toBe("cluster");
    expect(cluster?.insight?.headline).toContain("classified as Growth style");
    expect(cluster?.insight?.headline).not.toContain("one High Growth bet");
    expect(cluster?.relationship?.basis).toBe("classification");
    expect(cluster?.reason).toContain("classification signal only");
  });

  it("does not rank the whole-mix fallback above a dominant holding", () => {
    const organization = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [
        { symbol: "META", current_weight: 25, mkt_value: 25_000 },
      ] as any,
    });

    const wholeMix = organization.decisions.candidates.find((candidate) => candidate.type === "whole_mix");
    expect(organization.decisions.candidates[0]?.symbol).toBe("META");
    expect(wholeMix?.largestPositionWeightPct).toBe(25);
    expect(wholeMix?.insight?.headline).not.toContain("No single holding explains");
  });

  it("uses the account currency for portfolio-level capital evidence", () => {
    const organization = buildWorkspaceOrganization({
      totalValue: 100_000,
      currency: "GBP",
      locale: "en-GB",
      holdings: [
        { symbol: "META", current_weight: 40, mkt_value: 40_000 },
        { symbol: "MSFT", current_weight: 35, mkt_value: 35_000 },
        { symbol: "AAPL", current_weight: 25, mkt_value: 25_000 },
      ] as any,
    });

    const meta = organization.decisions.candidates.find((candidate) => candidate.id === "single:META");
    expect(meta?.evidence[0]).toEqual(expect.objectContaining({ label: "Position value", value: "£40.0K" }));
    expect(meta?.evidence[0]?.detail).toContain("£40.0K");
  });
});
