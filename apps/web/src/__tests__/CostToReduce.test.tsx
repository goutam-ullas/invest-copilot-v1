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
});
