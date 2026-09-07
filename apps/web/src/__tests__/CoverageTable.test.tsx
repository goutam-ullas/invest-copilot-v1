import React from "react";
import { describe, it, expect, vi } from "vitest";
vi.mock("@/lib/client", () => ({ getConvictionCoverage: vi.fn() }));
import { render, screen, fireEvent } from "@testing-library/react";
import { CoverageTable } from "@/components/portfolio/CoverageTable";
import type { ConvictionCoverage } from "@/lib/types";

const DATA: ConvictionCoverage = {
  ok: true,
  coverage: { n_holdings: 3, n_with_view: 1, money_pct: 57.5, n_with_read: 2 },
  holdings: [
    { symbol: "NVDA", weight_pct: 57.5, unrealized_pnl_pct: 130, structure: { version: 12, status: "active" }, last_print: "2026-07-26",
      read: { as_of: "2026-09-07", spot: 230.36, trend_price: 361.01, common_growth_delta: -0.061 },
      view: { stance: "hold", created_at: "2026-09-07", revisit: "data center growth < 24% at next print" } },
    { symbol: "MSFT", weight_pct: 25, unrealized_pnl_pct: 25, structure: { version: 18, status: "active" }, last_print: "2026-06-30",
      read: { as_of: "2026-09-07", spot: 499.7, trend_price: 528.08, common_growth_delta: -0.013 }, view: null },
    { symbol: "KO", weight_pct: 17.5, unrealized_pnl_pct: -30, structure: null, last_print: null, read: null, view: null },
  ],
};

describe("the coverage table", () => {
  it("reads the north star as a sentence and one row per holding, and opens a name on click", () => {
    const open = vi.fn();
    render(<CoverageTable initial={DATA} onOpen={open} />);
    expect(screen.getByText(/holdings,/).textContent).toMatch(/1 of 3 holdings, 58% of the money, have a view you recorded/);
    expect(screen.getByText(/1 name has no read yet/)).toBeTruthy();
    expect(screen.getByText("hold", { selector: "b" })).toBeTruthy();
    expect(screen.getAllByText(/no view recorded/).length).toBe(2);
    expect(screen.getByText(/-6\.1%/)).toBeTruthy();
    expect(screen.getAllByText(/no read yet/).length).toBe(2);                              // the readout and KO's row
    fireEvent.click(screen.getByText("MSFT"));
    expect(open).toHaveBeenCalledWith("MSFT");
    expect(document.body.textContent).not.toMatch(/verdict|conviction|Undervalued|POSITIVE/i);
  });
});
