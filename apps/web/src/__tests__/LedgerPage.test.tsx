/** The read ledger page: the claim per driver, sealed, and the next print beside it. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getReadLedger: vi.fn() }));
vi.mock("@/components/landing/LandingNav", () => ({ LandingNav: () => <nav /> }));
import LedgerPage from "@/app/ledger/page";
import { ledgerIsStale, lastWeekdayBefore } from "@/lib/ledgerStale";

const data: any = {
  ok: true, region: "us", generated_at: "2026-09-11T10:00:00+00:00",
  counts: {
    reads: 2, names: 1, read_days: 1, pending: 1, above: 1, below: 0, at: 0, first_read: "2026-09-11", last_read: "2026-09-11",
    market: { scored: 1, confirmed: 1, business_cleared_market_disagreed: 0, business_missed_market_rose: 0, inconclusive: 0, no_market_data: 0, pending_print: 1 },
  },
  rule: { claim: "The rate is the claim.", score: "The next print scores the business bar; the market window tests whether it mattered.", seal: "A digest over the claim columns.", not_a_call: "Not a personalized call.", tolerance: "'At' means within 0.25 points." },
  rows: [
    { symbol: "NVDA", read_at: "2026-09-11", structure_version: 12, driver_id: "data_center_revenue_growth", driver_label: "Data Center revenue", unit: "pct", kind: "growth",
      price_needs: 0.24, trend: 0.40, last_print: 1.17, last_print_period: "2026-07-26", spot: 230.36, digest: "abc123def456abc1", next_print: null, next_print_period: null, next_print_source: null, outcome: "pending", scored_at: null },
    { symbol: "NVDA", read_at: "2026-09-11", structure_version: 12, driver_id: "gaap_gross_margin", driver_label: "GAAP gross margin", unit: "ratio", kind: "rate",
      price_needs: 0.72, trend: 0.75, last_print: 0.75, last_print_period: "2026-07-26", spot: 230.36, digest: "0f0f0f0f0f0f0f0f", next_print: 0.74, next_print_period: "2026-10-25", next_print_source: "press_release", outcome: "above", scored_at: "2026-11-20",
      market_reaction: { status: "scored", classification: "confirmed", event_date: "2026-11-20", event_date_source: "source_date", window_days: 5, entry_date: "2026-11-20", exit_date: "2026-11-27", stock_return: 0.083, benchmark_symbol: "SPY", benchmark_return: 0.027, excess_return: 0.056, basis: "benchmark_adjusted" } },
  ],
};

describe("LedgerPage", () => {
  it("shows the claim, the seal and the next print beside it, and never a verdict", async () => {
    const client = await import("@/lib/client");
    (client.getReadLedger as any).mockResolvedValue(data);
    render(<LedgerPage />);
    await waitFor(() => expect(screen.getByText("The rate is the claim.")).toBeTruthy());
    expect(screen.getByTestId("count-pending").textContent).toContain("1");
    expect(screen.getByTestId("count-scored").textContent).toContain("1 printed above, 0 below, 0 at");
    expect(screen.getByTestId("count-market").textContent).toContain("1 validated");
    expect(screen.getByText("+24.0%")).toBeTruthy();                             // what the price needed
    expect(screen.getByText("pending the next print")).toBeTruthy();
    expect(screen.getByText(/above · printed 74.0% for 2026-10-25/)).toBeTruthy();
    expect(screen.getByText(/NVDA \+8.3%/)).toBeTruthy();
    expect(screen.getAllByText("Validated").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("The ledger tests the read twice: business print first, stock reaction second.")).toBeTruthy();
    expect(screen.getByTestId("proof-validated").textContent).toContain("1");
    expect(screen.getByTestId("proof-challenged").textContent).toContain("0");
    expect(screen.getByTestId("proof-waiting").textContent).toContain("1");
    expect(screen.getByText(/Dawo said GAAP gross margin needed 72.0%; the next print was 74.0%, above the bar and NVDA moved \+8.3%, \+5.6% versus SPY/)).toBeTruthy();
    // Pass 3 (U3): the seal shows its first eight characters; the full digest is the cell's title.
    const seal = screen.getAllByTestId("seal-short")[0];
    expect(seal.textContent).toBe("abc123de");
    expect(seal.closest("td")?.getAttribute("title")).toBe("abc123def456abc1");
    expect(document.body.textContent).not.toMatch(/POSITIVE|NEGATIVE|hit rate|verdict to adopt|universal buy/);
    fireEvent.click(screen.getByText("waiting"));
    await waitFor(() => expect(screen.getByText(/Forward evidence · 1/)).toBeTruthy());
  });

  it("says so when the ledger has missed a trading day (register item 67)", async () => {
    // Monday: the last weekday before it is Friday.
    expect(lastWeekdayBefore(new Date("2026-09-14T09:00:00Z"))).toBe("2026-09-11");
    expect(ledgerIsStale("2026-09-11", new Date("2026-09-14T09:00:00Z"))).toBe(false);   // Friday's row, seen on Monday: fine
    expect(ledgerIsStale("2026-09-10", new Date("2026-09-14T09:00:00Z"))).toBe(true);    // Thursday's row: Friday was missed
    expect(ledgerIsStale("2026-09-12", new Date("2026-09-13T09:00:00Z"))).toBe(false);   // a Saturday read, seen on Sunday
    expect(ledgerIsStale(null)).toBe(false);
    const client = await import("@/lib/client");
    (client.getReadLedger as any).mockResolvedValue({ ...data, counts: { ...data.counts, last_read: "2000-01-03" } });
    render(<LedgerPage />);
    await waitFor(() => expect(screen.getByTestId("ledger-stale").textContent).toContain("No read has been recorded since 2000-01-03"));
  });

  it("lists one driver per name by default and every driver on request", async () => {
    const client = await import("@/lib/client");
    (client.getReadLedger as any).mockResolvedValue(data);
    render(<LedgerPage />);
    await waitFor(() => expect(screen.getByTestId("all-drivers").textContent).toBe("one driver per name"));
    expect((client.getReadLedger as any).mock.calls.at(-1)).toEqual(["us", 500, false]);
    fireEvent.click(screen.getByTestId("all-drivers"));
    await waitFor(() => expect((client.getReadLedger as any).mock.calls.at(-1)).toEqual(["us", 500, true]));
    expect(screen.getByTestId("all-drivers").textContent).toBe("every driver");
  });
});
