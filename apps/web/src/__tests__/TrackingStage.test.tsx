/** Register items 35 and 36: the tracking stage quotes the band the person
 *  set, and names what the plan's valuation left out. */
import React from "react";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getIps: vi.fn() }));
vi.mock("@/components/plan/FrontierStage", () => ({ SLEEVE_COLOURS: {} }));

import { TrackingStage } from "@/components/plan/TrackingStage";

const plan: any = {
  id: 7, name: "p", stage: "tracking", account_id: null, residence: "us", base_currency: "USD",
  position: { total_value: 72500, holding_count: 6, holdings: [], unpriced: [{ symbol: "RYCEY", quantity: 50 }, { symbol: "HSBA.L", quantity: 10 }] },
  target: { risk_point: "R10", name: null, weights: { global_equity: 0.7, cash: 0.3 }, equity_share: 0.7, vocabulary: "sleeves", source: "researched_point", authored_by: "u", authored_at: "2026-09-01" },
  rationale: "because", created_at: "2026-09-01", updated_at: "2026-09-01",
};

describe("TrackingStage", () => {
  beforeEach(async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockReset();
  });

  it("quotes the policy's band and names the unpriced holdings", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue({ ok: true, current: { drift_band_pct: 5, single_name_limit_pct: 10 } });
    render(<TrackingStage plan={plan} currency="USD" />);
    await waitFor(() => expect(screen.getByText(/more than 5 points away/)).toBeTruthy());
    expect(screen.queryByText(/ten points/)).toBeNull();
    expect(screen.getByText(/6 priced holdings then/)).toBeTruthy();
    expect(screen.getByText(/RYCEY, HSBA\.L had no price and are not counted/)).toBeTruthy();
    // Register 34: the policy's single-company limit is a trigger of its own.
    expect(screen.getByText("A name back above your 10% limit")).toBeTruthy();
    expect(screen.getByText(/is the policy asking to be re-read, not a sale/)).toBeTruthy();
  });

  it("does not show a dangling dash when the target has no named risk point", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue(null);
    render(<TrackingStage plan={{ ...plan, target: { ...plan.target, risk_point: null } }} currency="USD" />);

    expect(screen.getByText("Target mix")).toBeTruthy();
    expect(screen.getByText("70% global equity")).toBeTruthy();
    expect(screen.queryByText("—")).toBeNull();
  });
});
