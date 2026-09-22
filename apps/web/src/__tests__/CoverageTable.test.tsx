import React from "react";
import { describe, it, expect, vi } from "vitest";
vi.mock("@/lib/client", () => ({ getConvictionCoverage: vi.fn() }));
import { render, screen, fireEvent } from "@testing-library/react";
import { CoverageTable } from "@/components/portfolio/CoverageTable";
import type { ConvictionCoverage } from "@/lib/types";
import { getConvictionCoverage } from "@/lib/client";

const DATA: ConvictionCoverage = {
  ok: true,
  coverage: { n_holdings: 3, n_with_view: 1, money_pct: 57.5, n_with_read: 2 },
  holdings: [
    { symbol: "NVDA", weight_pct: 57.5, unrealized_pnl_pct: 130, structure: { version: 12, status: "active" }, last_print: "2026-07-26",
      read: { as_of: "2026-09-07", spot: 230.36, trend_price: 361.01, common_growth_delta: -0.061, analysis_version: 12 },
      analysis_version: 12, read_consistent: true, read_consistency: { status: "pass", structure_version: 12, context_version: 12 },
      view: { stance: "hold", created_at: "2026-09-07", revisit: "data center growth < 24% at next print" } },
    { symbol: "MSFT", weight_pct: 25, unrealized_pnl_pct: 25, structure: { version: 18, status: "active" }, last_print: "2026-06-30",
      read: { as_of: "2026-09-07", spot: 499.7, trend_price: 528.08, common_growth_delta: -0.013, analysis_version: 18 },
      analysis_version: 18, read_consistent: true, read_consistency: { status: "pass", structure_version: 18, context_version: 18 },
      view: null },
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
    expect(document.querySelector("td[title*='-6.1%']")).toBeTruthy();                  // the common delta, now the cell's title
    expect(screen.getAllByText(/no read yet/).length).toBe(2);                              // the readout and KO's row
    fireEvent.click(screen.getByText("MSFT"));
    expect(open).toHaveBeenCalledWith("MSFT");
    expect(document.body.textContent).not.toMatch(/verdict|conviction|Undervalued|POSITIVE/i);
  });

  it("labels demo views as pre-recorded sample state, not the user's own dated views", () => {
    render(<CoverageTable initial={DATA} isDemo />);
    expect(screen.getByText(/sample views pre-recorded for this demo/i)).toBeTruthy();
    expect(screen.getByText(/Sample view:/).textContent).toContain("hold");
    expect(document.body.textContent).not.toContain("have a view you recorded");
    expect(document.body.textContent).not.toContain("Sep 7");
  });

  it("keeps long recorded views out of the mobile table row and opens detail separately", () => {
    const open = vi.fn();
    render(<CoverageTable initial={DATA} onOpen={open} />);
    fireEvent.click(screen.getByRole("button", { name: /show full view for nvda/i }));
    expect(open).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: /nvda/i });
    expect(dialog.textContent).toContain("HOLD");
    expect(dialog.textContent).toContain("Revisit: data center growth < 24% at next print");
    fireEvent.click(screen.getByRole("button", { name: /open msft read/i }));
    expect(open).toHaveBeenCalledWith("MSFT");
  });

  it("the book (What the Price Needs, release 3): what each price rests on, its bar, the state against it, the user's bar, and the shared dependency", () => {
    const book: any = { ...DATA,
      holdings: [
        { ...DATA.holdings![0], rests_on: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", bar: 0.2246, trend: 0.40, last_print: 1.17, alone_unreachable: false, state: "cleared", your_bar: 0.30, your_state: "above" } },
        { ...DATA.holdings![1], rests_on: { driver_id: "m365_growth", label: "M365 commercial cloud growth", bar: null, trend: 0.15, last_print: 0.16, alone_unreachable: true, state: "not observable", your_bar: null, your_state: null } },
        DATA.holdings![2],
      ],
      shared_dependencies: [{ counterparty: "META", symbols: ["NVDA", "MSFT"], weight_pct: 82.5 }] };
    render(<CoverageTable initial={book} />);
    const table = screen.getByRole("table", { name: /holdings and recorded views/ });
    expect(table.textContent).toContain("Data Center Revenue");
    expect(table.textContent).toContain("needs +22%");
    expect(table.textContent).toContain("cleared");
    expect(table.textContent).toContain("+30%");
    expect(table.textContent).toContain("above");
    expect(table.textContent).toContain("can't reach it alone");
    expect(screen.getAllByText(/no read yet/).length).toBe(2);                              // unchanged: the readout and KO's row
    expect(screen.getByTestId("shared-dependencies").textContent).toContain("NVDA, MSFT share customer-demand evidence from META (83% of the book)");
  });

  it("falls back to core holdings when coverage is slow or unavailable", async () => {
    vi.mocked(getConvictionCoverage).mockRejectedValueOnce(new Error("Request timeout after 30s"));
    render(<CoverageTable fallbackHoldings={[
      { symbol: "NVDA", qty: 25, mkt_value: 5450, current_weight: 5.7, unrealized_pnl_pct: 156.7 },
      { symbol: "UBER", qty: 60, mkt_value: 4300, current_weight: 4.4, unrealized_pnl_pct: 5.4 },
    ] as any} />);
    expect(await screen.findByText(/Showing holdings immediately/)).toBeTruthy();
    expect(screen.getByText("NVDA")).toBeTruthy();
    expect(screen.getByText("UBER")).toBeTruthy();
    expect(screen.getAllByText(/open read/).length).toBe(2);
    expect(document.body.textContent).not.toContain("Coverage could not be loaded");
  });

  it("does not print stale price-needs figures when the portfolio row is not bound to the active read version", () => {
    const stale: ConvictionCoverage = {
      ...DATA,
      holdings: [{
        ...DATA.holdings![0],
        analysis_version: 13,
        read: { ...DATA.holdings![0].read!, common_growth_delta: 0.56, analysis_version: 12 },
        read_consistent: false,
        read_consistency: { status: "missing_canonical_context", structure_version: 13, context_version: 12 },
        rests_on: { driver_id: "data_center_revenue_growth", label: "Data Center Revenue", bar: 0.56, trend: 0.40, last_print: 1.17, alone_unreachable: false, state: "cleared", your_bar: null, your_state: null },
      }],
    };
    render(<CoverageTable initial={stale} />);
    expect(screen.getByText(/Read snapshot refreshing/)).toBeTruthy();
    expect(document.body.textContent).toContain("latest active read v13");
    expect(document.body.textContent).not.toContain("needs +56%");
  });
});
