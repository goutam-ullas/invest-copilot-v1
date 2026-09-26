import { describe, expect, it } from "vitest";
import { buildPlanDecisionImpact } from "@/components/plan/PlanDecisionImpact";
import {
  fractionToPercentagePoints,
  percentagePoints,
  percentagePointsToFraction,
} from "@/lib/weightUnits";

describe("portfolio weight units", () => {
  it("converts only when the caller declares the source unit", () => {
    expect(percentagePoints(0.97)).toBe(0.97);
    expect(percentagePointsToFraction(0.97)).toBeCloseTo(0.0097);
    expect(fractionToPercentagePoints(0.0097)).toBeCloseTo(0.97);
    expect(percentagePointsToFraction(null)).toBeNull();
  });

  it("keeps sub-1% holdings and themes small in decision-impact calculations", () => {
    const impact = buildPlanDecisionImpact({
      concentration: {
        ok: true,
        symbol: "RBLX",
        broker_weight: 0.0097,
        combined_weight: 0.0097,
        notable: false,
        headline: "",
        basis: "",
      },
      targetWeight: 0.0097,
      targetSelected: false,
      taxMap: null,
      seed: null,
      xray: {
        xray: {
          theme_weights: [
            { theme: "Gaming", weight_pct: 0.9, top_holdings: ["RBLX", "MSFT"] },
          ],
        },
      } as any,
      risk: null,
      holdings: [
        { symbol: "RBLX", current_weight: 0.97, mkt_value: 970, sector: "Communication Services" },
        { symbol: "MSFT", current_weight: 30, mkt_value: 30_000, sector: "Technology" },
      ],
      coverage: null,
      replacementMode: "de_risk",
      currency: "USD",
    });

    expect(impact.currentWeight).toBeCloseTo(0.0097);
    expect(impact.hidden.themeWeight).toBeCloseTo(0.009);
    expect(impact.hidden.sectorWeight).toBeCloseTo(0.0097);
  });
});
