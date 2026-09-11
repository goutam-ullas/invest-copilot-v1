/** Register 34: the headline's figure can become the policy's limit. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getCostToReduce: vi.fn() }));
import { CostToReduce } from "@/components/plan/CostToReduce";

const conc: any = { ok: true, symbol: "NVDA", broker_weight: 0.29, notable: true };

describe("CostToReduce", () => {
  it("prices a cut, then offers to write that figure as the single-company limit", async () => {
    const client = await import("@/lib/client");
    (client.getCostToReduce as any).mockResolvedValue({ ok: true, symbol: "NVDA", nothing_to_do: false, current_weight: 0.29, to_weight: 0.1,
      sell_value: 19000, realised_gain: 5000, estimated_tax: 1000, currency: "USD", routes: [] });
    const onSetLimit = vi.fn();
    render(<CostToReduce concentration={conc} onSetLimit={onSetLimit} />);
    expect(screen.queryByText(/as my single-company limit/)).toBeNull();          // nothing priced yet
    fireEvent.click(screen.getByText("10%"));
    await waitFor(() => expect(screen.getByText(/Write 10% as my single-company limit/)).toBeTruthy());
    fireEvent.click(screen.getByText(/Write 10% as my single-company limit/));
    expect(onSetLimit).toHaveBeenCalledWith(0.1);
  });

  it("shows the lots behind the figure and the sale costed both ways when a lot is about to turn long-term", async () => {
    const client = await import("@/lib/client");
    (client.getCostToReduce as any).mockResolvedValue({
      ok: true, symbol: "NVDA", nothing_to_do: false, current_weight: 0.29, to_weight: 0.1, currency: "USD",
      sell_value: 69000, realised_gain: 20700, estimated_tax: 4140, trading_cost: 70, total_cost: 4210,
      lots: [
        { acquired: "2025-06-15", quantity: 120, proceeds: 21000, realised_gain: 1900, term: "short", days_to_long_term: 47, fraction_of_lot: 1 },
        { acquired: "2024-01-10", quantity: 180, proceeds: 24000, realised_gain: 6100, term: "long", days_to_long_term: null, fraction_of_lot: 0.5 },
      ],
      if_waited: { days: 47, lots_crossing: 1, estimated_tax: 3110, total_cost: 3180, basis: "1 lot crosses into long-term treatment within 47 days; this is the same sale at today's prices with that lot taxed as long-term." },
    });
    render(<CostToReduce concentration={conc} />);
    fireEvent.click(screen.getByText("10%"));
    await waitFor(() => expect(screen.getByRole("table", { name: /lots sold/ })).toBeTruthy());
    expect(screen.getByText(/long-term in 47 days/)).toBeTruthy();
    expect(screen.getByText("Jun 2025")).toBeTruthy();
    expect(screen.getByText(/· part/)).toBeTruthy();
    const bars = screen.getByRole("img", { name: /All-in cost/ });
    expect(bars.textContent).toContain("Sell today");
    expect(bars.textContent).toContain("In 47 days");
    expect(bars.textContent).toContain("$3.2k");            // the product's own money format
    expect(screen.queryByText(/Tax$/)).toBeNull();                       // no per-lot tax column
  });

  it("draws no comparison and no table when the response has neither", async () => {
    const client = await import("@/lib/client");
    (client.getCostToReduce as any).mockResolvedValue({ ok: true, symbol: "NVDA", nothing_to_do: false, current_weight: 0.29, to_weight: 0.1,
      sell_value: 19000, realised_gain: 5000, estimated_tax: 1000, total_cost: 1019, currency: "USD", lots: [], if_waited: null });
    render(<CostToReduce concentration={conc} />);
    fireEvent.click(screen.getByText("10%"));
    await waitFor(() => expect(screen.getByText("You would sell")).toBeTruthy());
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("img", { name: /All-in cost/ })).toBeNull();
  });

  it("says so instead of drawing two equal bars when waiting would not change the figure", async () => {
    const client = await import("@/lib/client");
    (client.getCostToReduce as any).mockResolvedValue({ ok: true, symbol: "NVDA", nothing_to_do: false, current_weight: 0.29, to_weight: 0.1, currency: "USD",
      sell_value: 14000, realised_gain: -2200, estimated_tax: 0, trading_cost: 14, total_cost: 14,
      lots: [{ acquired: "2025-11-01", quantity: 7.5, proceeds: 6400, realised_gain: -4500, term: "short", days_to_long_term: 66, fraction_of_lot: 1 }],
      if_waited: { days: 66, lots_crossing: 1, estimated_tax: 0, total_cost: 14, basis: "1 lot crosses…" } });
    render(<CostToReduce concentration={conc} />);
    fireEvent.click(screen.getByText("10%"));
    await waitFor(() => expect(screen.getByText(/would not change this figure/)).toBeTruthy());
    expect(screen.queryByRole("img", { name: /All-in cost/ })).toBeNull();
  });
});
