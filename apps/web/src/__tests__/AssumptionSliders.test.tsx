import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AssumptionSliders } from "@/components/canvas/AssumptionSliders";

const recalcDCF = vi.fn();

vi.mock("@/lib/client", () => ({
  recalcDCF: (...a: unknown[]) => recalcDCF(...a),
}));

const baseResult = {
  ok: true,
  symbol: "NVDA",
  scenario: "base",
  implied_price: 50,
  current_price: 100,
  upside_pct: -50,
  revenue_cagr: 0.10,
  ebitda_margin_y5: 0.20,
  wacc_used: 0.09,
  terminal_value: 1_000,
  fcf_projections: [],
  overrides_applied: {},
  baseline: {},
};

beforeEach(() => {
  recalcDCF.mockReset();
  recalcDCF.mockImplementation((_symbol, _scenario, overrides) => {
    const growth = (overrides as Record<string, number>).revenue_growth_cagr;
    return Promise.resolve({
      ...baseResult,
      implied_price: growth === 0.20 ? 75 : 50,
      revenue_cagr: growth,
      overrides_applied: overrides,
    });
  });
});

describe("AssumptionSliders", () => {
  it("anchors an immediate user edit on the analyst assumptions, not the edited result", async () => {
    const onRecalcResult = vi.fn();
    render(
      <AssumptionSliders
        symbol="NVDA"
        defaults={{
          revenue_growth_cagr: 0.10,
          margin_y5: 0.20,
          wacc: 0.09,
          terminal_growth: 0.025,
          exit_multiple: 18,
        }}
        originalPrice={100}
        onRecalcResult={onRecalcResult}
      />,
    );

    fireEvent.change(screen.getByLabelText("Company Rev CAGR"), { target: { value: "0.20" } });

    await waitFor(() => {
      expect(onRecalcResult).toHaveBeenCalledWith(
        expect.objectContaining({ implied_price: 150 }),
      );
    }, { timeout: 1500 });

    expect(recalcDCF.mock.calls.map((c) => c[2].revenue_growth_cagr)).toEqual([0.10, 0.20]);
  });
});
