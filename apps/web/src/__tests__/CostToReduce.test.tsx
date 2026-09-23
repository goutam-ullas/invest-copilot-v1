/** Register 34: the headline's figure can become the policy's limit. */
import React from "react";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getTaxCostMap: vi.fn() }));
import { CostToReduce } from "@/components/plan/CostToReduce";

const conc: any = { ok: true, symbol: "NVDA", broker_weight: 0.29, notable: true };

function mapResponse(point: any) {
  const selected = {
    ok: true, symbol: "NVDA", nothing_to_do: false, current_weight: 0.29, current_value: 100000, to_weight: 0.1,
    sell_value: 19000, realised_gain: 5000, estimated_tax: 1000, trading_cost: 19, total_cost: 1019,
    cost_per_pound_moved: 0.0536, lots_used: point.lots?.length ?? 0, lots: [], if_waited: null,
    ...point,
  };
  return {
    ok: true, symbol: "NVDA", currency: "USD", current_weight: 0.29, current_value: 100000,
    points: [
      { ok: true, symbol: "NVDA", nothing_to_do: true, current_weight: 0.29, current_value: 100000, to_weight: 0.29, sell_value: 0, realised_gain: 0, estimated_tax: 0, trading_cost: 0, total_cost: 0, lots: [], if_waited: null },
      selected,
    ],
    frontier: [
      { to_weight: 0.29, nothing_to_do: true, sell_value: 0, realised_gain: 0, estimated_tax: 0, trading_cost: 0, total_cost: 0, shortfall: 0, lots_used: 0, cost_per_pound_moved: null, exposure_points_moved: 0, cost_per_weight_point: null },
      { to_weight: selected.to_weight, nothing_to_do: false, sell_value: selected.sell_value, realised_gain: selected.realised_gain, estimated_tax: selected.estimated_tax, trading_cost: selected.trading_cost, total_cost: selected.total_cost, shortfall: selected.shortfall ?? 0, lots_used: selected.lots_used ?? 0, cost_per_pound_moved: selected.cost_per_pound_moved, exposure_points_moved: 19, cost_per_weight_point: 54 },
    ],
    data_quality: { status: "pass", holding_value: 100000, mapped_lot_value: 100000, unmapped_value: 0, overmapped_value: 0, lot_coverage: 1, lot_count: 3, unconvertible_lots: 0 },
    cost_assumption: { basis_points: 10, basis: "10 bps" },
    basis: "Each row uses the same math.",
  };
}

describe("CostToReduce", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("prices a cut, then offers to write that figure as the single-company limit", async () => {
    const client = await import("@/lib/client");
    (client.getTaxCostMap as any).mockResolvedValue(mapResponse({ to_weight: 0.1 }));
    const onSetLimit = vi.fn();
    render(<CostToReduce concentration={conc} onSetLimit={onSetLimit} />);
    expect(document.querySelector("[data-tax-cost-map-ready='false']")).toBeTruthy();
    expect(screen.queryByText(/as my single-company limit/)).toBeNull();          // nothing priced yet
    await waitFor(() => expect(screen.getByText(/Write 10% as my single-company limit/)).toBeTruthy());
    expect(document.querySelector("[data-tax-cost-map-ready='true']")).toBeTruthy();
    fireEvent.click(screen.getByText(/Write 10% as my single-company limit/));
    expect(onSetLimit).toHaveBeenCalledWith(0.1);
  });

  it("shows the lots behind the figure and the sale costed both ways when a lot is about to turn long-term", async () => {
    const client = await import("@/lib/client");
    (client.getTaxCostMap as any).mockResolvedValue(mapResponse({
      sell_value: 69000, realised_gain: 20700, estimated_tax: 4140, trading_cost: 70, total_cost: 4210,
      lots: [
        { acquired: "2025-06-15", quantity: 120, proceeds: 21000, realised_gain: 1900, term: "short", days_to_long_term: 47, fraction_of_lot: 1 },
        { acquired: "2024-01-10", quantity: 180, proceeds: 24000, realised_gain: 6100, term: "long", days_to_long_term: null, fraction_of_lot: 0.5 },
      ],
      if_waited: { days: 47, lots_crossing: 1, estimated_tax: 3110, total_cost: 3180, basis: "1 lot crosses into long-term treatment within 47 days; this is the same sale at today's prices with that lot taxed as long-term." },
    }));
    render(<CostToReduce concentration={conc} />);
    const lotsTable = await screen.findByRole("table", { name: /lots sold/ });
    expect(screen.getByText(/long-term in 47 days/)).toBeTruthy();
    expect(screen.getByText("Jun 2025")).toBeTruthy();
    expect(screen.getByText(/· part/)).toBeTruthy();
    const bars = screen.getByRole("img", { name: /All-in cost/ });
    expect(bars.textContent).toContain("Sell today");
    expect(bars.textContent).toContain("In 47 days");
    expect(bars.textContent).toContain("$3.2k");            // the product's own money format
    expect(within(lotsTable).queryByText(/Tax$/)).toBeNull();            // no per-lot tax column
  });

  it("draws no lot table or timing comparison when the selected row has neither", async () => {
    const client = await import("@/lib/client");
    (client.getTaxCostMap as any).mockResolvedValue(mapResponse({ lots: [], if_waited: null }));
    render(<CostToReduce concentration={conc} />);
    await waitFor(() => expect(screen.getByText("You would sell")).toBeTruthy());
    expect(screen.queryByRole("table", { name: /lots sold/ })).toBeNull();
    expect(screen.queryByRole("img", { name: /All-in cost/ })).toBeNull();
  });

  it("says so instead of drawing two equal bars when waiting would not change the figure", async () => {
    const client = await import("@/lib/client");
    (client.getTaxCostMap as any).mockResolvedValue(mapResponse({
      sell_value: 14000, realised_gain: -2200, estimated_tax: 0, trading_cost: 14, total_cost: 14,
      lots: [{ acquired: "2025-11-01", quantity: 7.5, proceeds: 6400, realised_gain: -4500, term: "short", days_to_long_term: 66, fraction_of_lot: 1 }],
      if_waited: { days: 66, lots_crossing: 1, estimated_tax: 0, total_cost: 14, basis: "1 lot crosses…" } }));
    render(<CostToReduce concentration={conc} />);
    await waitFor(() => expect(screen.getByText(/would not change this figure/)).toBeTruthy());
    expect(screen.queryByRole("img", { name: /All-in cost/ })).toBeNull();
  });

  it("surfaces loss-sale constraints from the selected map row", async () => {
    const client = await import("@/lib/client");
    (client.getTaxCostMap as any).mockResolvedValue(mapResponse({
      sell_value: 14000,
      realised_gain: -2200,
      estimated_tax: 0,
      trading_cost: 14,
      total_cost: 14,
      wash_sale_risks: {
        applies: true,
        rule: "US wash-sale rule (IRC §1091)",
        window_days: 30,
        already_disallowed: [
          { symbol: "NVDA", loss_at_stake: -2200, purchases_in_window: [], consequence: "recent purchase" },
        ],
        losses_to_protect: [],
        constraint: "Do not reacquire substantially identical shares inside the 30-day window if you need this loss.",
        not_checked: "Dividend reinvestments and spouse accounts are not checked.",
      },
    }));

    render(<CostToReduce concentration={conc} />);

    await waitFor(() => expect(screen.getByText("Loss-sale guard")).toBeTruthy());
    expect(screen.getByText(/US wash-sale rule/)).toBeTruthy();
    expect(screen.getByText(/NVDA: \$2.2k loss may be deferred/)).toBeTruthy();
    expect(screen.getByText(/Dividend reinvestments/)).toBeTruthy();
  });
});
