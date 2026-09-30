import { describe, expect, it, vi } from "vitest";
import { contributionRouteMath, routeNarrativeFor } from "@/components/plan/PathStage";

vi.mock("@/lib/supabase", () => ({
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: null } }),
      onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: vi.fn() } } })),
    },
  },
}));

function route(years: number, cost: number): any {
  return {
    years,
    label: `${years} year`,
    steps: [],
    total_proceeds: 0,
    total_transaction_cost: 0,
    total_net_proceeds: 0,
    cost_bps: 0,
    cost_basis_method: "lot_selection",
    total_realised_gain: 0,
    total_estimated_tax: cost,
    total_cost_of_route: cost,
    tax_fully_estimated: true,
    unfilled_amount: 0,
    exposure_note: "",
  };
}

describe("PathStage route narrative", () => {
  it("does not claim staged execution saves tax when the immediate route is cheaper", () => {
    const narrative = routeNarrativeFor({ routes: [route(1, 1200), route(2, 1400), route(3, 1500)] }, "USD");

    expect(narrative.lede).toContain("fastest route is also the lowest explicit cost");
    expect(narrative.note).toContain("Staging is not automatically a tax saver");
  });

  it("does describe the exposure trade when staging is actually cheaper", () => {
    const narrative = routeNarrativeFor({ routes: [route(1, 1500), route(2, 1200), route(3, 1400)] }, "USD");

    expect(narrative.lede).toContain("staging lowers estimated explicit cost");
    expect(narrative.note).toContain("versus $1.5k all at once");
  });

  it("computes the no-sale capital needed to dilute a named target", () => {
    const result = contributionRouteMath({
      total_value: 100_000,
      name_reductions: [{ current_value: 42_000 }],
      position_targets: { TSM: 0.12, MSFT: 0.1, NVDA: 0.08 },
    } as any, 2_000);

    expect(result.requiredContribution).toBeCloseTo(40_000, 2);
    expect(result.months).toBe(20);
  });
});
