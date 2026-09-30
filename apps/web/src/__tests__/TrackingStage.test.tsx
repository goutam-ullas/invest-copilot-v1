/** Register items 35 and 36: the tracking stage quotes the band the person
 *  set, and names what the plan's valuation left out. */
import React from "react";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { SAVED_REVISIT_TRIGGERS_KEY } from "@/lib/manualConcentration";

vi.mock("@/lib/client", () => ({ getIps: vi.fn() }));
vi.mock("@/components/plan/FrontierStage", () => ({ SLEEVE_COLOURS: {} }));

import { TrackingStage } from "@/components/plan/TrackingStage";

const plan: any = {
  id: 7, name: "p", stage: "tracking", account_id: null, residence: "us", base_currency: "USD",
  position: { total_value: 72500, holding_count: 6, holdings: [], unpriced: [{ symbol: "RYCEY", quantity: 50 }, { symbol: "HSBA.L", quantity: 10 }] },
  target: { risk_point: "R10", name: null, weights: { global_equity: 0.7, cash: 0.3 }, equity_share: 0.7, vocabulary: "sleeves", source: "researched_point", authored_by: "u", authored_at: "2026-09-01" },
  rationale: "because", created_at: "2026-09-01", updated_at: "2026-09-01",
};

function installLocalStorage() {
  const store = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, String(value)),
      removeItem: (key: string) => store.delete(key),
      clear: () => store.clear(),
    },
  });
}

describe("TrackingStage", () => {
  beforeEach(async () => {
    installLocalStorage();
    window.localStorage.clear();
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

  it("renders a deliberate hold when the route has no trade-detail arrays", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue({
      ok: true,
      current: { rationale: "The current size is intentional.", revisit: ["The research reason changes."] },
    });

    expect(() => render(
      <TrackingStage
        plan={plan}
        currency="USD"
        route={{ already_at_target: true } as any}
        concentration={{ ok: true, symbol: "META", notable: true, broker_weight: 0.26, headline: "", basis: "" }}
      />,
    )).not.toThrow();

    await waitFor(() => expect(screen.getByText("Already at target")).toBeTruthy());
  });

  it("shows revisit triggers saved from the manual quick check", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue(null);
    window.localStorage.setItem(SAVED_REVISIT_TRIGGERS_KEY, JSON.stringify([
      {
        id: "quick-1",
        symbol: "ACME",
        kind: "vest_date",
        label: "Vest date",
        date: "2000-01-01",
        note: "Next vest; decide whether new shares are held or sold on vest.",
        exposurePct: 41.5,
        targetWeightPct: 15,
        createdAt: "2026-09-22T00:00:00.000Z",
        source: "manual_check",
      },
    ]));

    render(<TrackingStage plan={plan} currency="USD" />);

    await waitFor(() => expect(screen.getByText("Saved from quick check")).toBeTruthy());
    expect(screen.getByText(/ACME: Vest date · Due now ·/)).toBeTruthy();
    expect(screen.getByText(/all-in exposure was 41\.5% against a 15% target/)).toBeTruthy();
  });

  it("puts the user's written revisit conditions into the watch list", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue({
      ok: true,
      current: {
        drift_band_pct: 6,
        single_name_limit_pct: null,
        rationale: "I want the tax cost to be worth the lower concentration risk.",
        created_at: "2026-09-02T00:00:00.000Z",
        revisit: [
          "My income no longer depends on the same company.",
          "The position grows back above the limit I wrote down.",
        ],
      },
    });

    render(<TrackingStage plan={plan} currency="USD" />);

    await waitFor(() => expect(screen.getByText("Written into this plan")).toBeTruthy());
    expect(screen.getByText("I want the tax cost to be worth the lower concentration risk.")).toBeTruthy();
    expect(screen.getByText("My income no longer depends on the same company.")).toBeTruthy();
    expect(screen.getByText("The position grows back above the limit I wrote down.")).toBeTruthy();
  });

  it("translates the saved decision into concrete monitoring jobs", async () => {
    const client = await import("@/lib/client");
    (client.getIps as any).mockResolvedValue({
      ok: true,
      current: {
        drift_band_pct: 5,
        single_name_limit_pct: 12,
        rationale: "I want the META position smaller but still intentional.",
        created_at: "2026-09-02T00:00:00.000Z",
        revisit: ["META grows back above the policy line."],
      },
    });

    render(
      <TrackingStage
        plan={plan}
        currency="USD"
        routeChoice={{
          id: "sale-2-year",
          kind: "sale",
          years: 2,
          label: "2-year route",
          totalCost: 18000,
          estimatedTax: 16000,
          transactionCost: 2000,
          exposureNote: "Staged exposure reduction",
          selectedAt: "2026-09-02T00:00:00.000Z",
        }}
        decisionImpact={{
          symbol: "META",
          currency: "USD",
          currentWeight: 0.26,
          targetWeight: 0.12,
          targetSelected: true,
          changeWeight: -0.14,
          movedWeight: 0.14,
          addWeight: 0,
          portfolioValue: 1_000_000,
          dollarsKept: 120_000,
          dollarsReduced: 140_000,
          dollarsAdded: 0,
          drawdownBefore: -0.078,
          drawdownAfter: -0.036,
          taxPoint: null,
          taxCoverage: 1,
          evidence: { label: "Read clears", detail: "Driver support is intact.", tone: "good", hasUserView: false },
          hidden: {
            themeWeight: null,
            themeLabel: null,
            themeTopHoldings: [],
            correlatedWeight: null,
            correlatedNames: [],
            sectorWeight: null,
            sectorLabel: null,
          },
          replacement: { mode: "de_risk", label: "Reduce single-name risk", read: "Keep the current asset-class shape.", tone: "good", scenario: null },
          replacementScenarios: [],
          dataGaps: [],
        } as any}
      />,
    );

    await waitFor(() => expect(screen.getByText("What Dawo will watch")).toBeTruthy());
    expect(screen.getByText("The record is now a set of monitoring jobs, not a note.")).toBeTruthy();
    expect(screen.getByText("META reduced to 12.0%")).toBeTruthy();
    expect(screen.getAllByText("2-year route").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("1 written condition")).toBeTruthy();
    expect(screen.getByText("12% name limit · 5 point drift band")).toBeTruthy();
    expect(screen.getByText("Evidence attached")).toBeTruthy();
  });
});
