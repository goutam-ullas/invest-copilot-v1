/** The public ledger page: counts, no rate below the floor, misses first,
 *  every view with its seal and per-horizon status. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getPublicLedger: vi.fn() }));
vi.mock("@/components/landing/LandingNav", () => ({ LandingNav: () => <nav /> }));
import LedgerPage from "@/app/ledger/page";

const data: any = {
  ok: true, region: "us", generated_at: "2026-09-11T10:00:00+00:00",
  counts: { views: 3, sealed: 1, symbols: 2, superseded: 1, stale: 1, by_view: { POSITIVE: 2, NEGATIVE: 1 },
    by_horizon: { "3mo": { evaluated: 2, hit: 1, miss: 1, pending: 1, unpriced: 0, sample_floor: 30, rate_stated: false, hit_rate: null, hit_rate_interval: null },
                  "6mo": { evaluated: 0, hit: 0, miss: 0, pending: 3, unpriced: 0, sample_floor: 30, rate_stated: false, hit_rate: null },
                  "12mo": { evaluated: 0, hit: 0, miss: 0, pending: 3, unpriced: 0, sample_floor: 30, rate_stated: false, hit_rate: null } } },
  rule: { positive_hit: "up at least 5% over the horizon", negative_hit: "down at least 5% over the horizon", neutral_hit: "within ±10% over the horizon",
    benchmark: "S&P 500 (SPY) over the same days", seal: "Each view is hashed and timestamped on the day it is published.", withdrawn: "Views are never withdrawn or edited.", sample_floor: 30 },
  misses: [{ symbol: "NVDA", published: "2026-05-14T00:00:00+00:00", view: "POSITIVE", horizon: "3mo", return_pct: -0.08, sp_return_pct: 0.02 }],
  rows: [
    { symbol: "NVDA", sector: "Tech", published: "2026-09-06T00:00:00+00:00", view: "POSITIVE", conviction: 60, target: 320, entry_price: 100, benchmark: "SPY", sealed: false, seal: null, superseded: false, stale: false,
      horizons: { "3mo": { state: "pending", due: "2026-12-05" }, "6mo": { state: "pending", due: "2027-03-05" }, "12mo": { state: "pending", due: "2027-09-06" } } },
    { symbol: "NVDA", sector: "Tech", published: "2026-05-14T00:00:00+00:00", view: "POSITIVE", conviction: 70, target: 300, entry_price: 100, benchmark: "SPY", sealed: true, seal: { digest: "abc123def456abc1", committed_at: "2026-05-14" }, superseded: true, stale: false,
      horizons: { "3mo": { state: "miss", return_pct: -0.08, sp_return_pct: 0.02, due: "2026-08-12" }, "6mo": { state: "pending", due: "2026-11-10" }, "12mo": { state: "pending", due: "2027-05-14" } } },
    { symbol: "ACME", sector: "Ind", published: "2026-05-14T00:00:00+00:00", view: "NEGATIVE", conviction: 55, target: 50, entry_price: 100, benchmark: "SPY", sealed: false, seal: null, superseded: false, stale: true,
      horizons: { "3mo": { state: "hit", return_pct: -0.12, sp_return_pct: 0.02, due: "2026-08-12" }, "6mo": { state: "pending", due: "2026-11-10" }, "12mo": { state: "pending", due: "2027-05-14" } } },
  ],
  truncated: false,
};

describe("LedgerPage", () => {
  it("states a rate with its interval once the floor is met", async () => {
    const client = await import("@/lib/client");
    const stated = { ...data, counts: { ...data.counts, by_horizon: { ...data.counts.by_horizon, "3mo": { evaluated: 1361, hit: 602, miss: 759, pending: 76, unpriced: 0, unscored: 902, sample_floor: 30, rate_stated: true, hit_rate: 0.4423, hit_rate_interval: [0.416, 0.469] } } } };
    (client.getPublicLedger as any).mockResolvedValue(stated);
    render(<LedgerPage />);
    await waitFor(() => expect(screen.getByTestId("horizon-3mo").textContent).toContain("44% hit"));
    expect(screen.getByTestId("horizon-3mo").textContent).toContain("(42–47%)");
  });

  it("shows the count, states no rate below the floor, lists the misses first and every view with its seal", async () => {
    const client = await import("@/lib/client");
    (client.getPublicLedger as any).mockResolvedValue(data);
    render(<LedgerPage />);
    await waitFor(() => expect(screen.getByText("2 of 30")).toBeTruthy());
    expect(screen.getByTestId("horizon-3mo").textContent).toContain("No rate until 30");
    expect(screen.queryByText(/% hit/)).toBeNull();                              // no accuracy claim
    expect(screen.getByText("The misses · 1")).toBeTruthy();
    expect(screen.getByText("abc123def456abc1")).toBeTruthy();                 // the seal digest
    expect(screen.getAllByText("not sealed").length).toBe(2);
    expect(screen.getByText("superseded")).toBeTruthy();
    expect(screen.getByText("stale")).toBeTruthy();
    expect(screen.getByText("Views are never withdrawn or edited.")).toBeTruthy();
    fireEvent.click(screen.getByText("misses"));
    await waitFor(() => expect(screen.getByText(/Every view · 1/)).toBeTruthy());
  });
});
