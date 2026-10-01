import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("@/lib/client", () => ({
  commitIps: vi.fn(),
  getIps: vi.fn(),
  getPositionSeed: vi.fn(),
  setTransitionTarget: vi.fn(),
}));
vi.mock("@/providers/PostHogProvider", () => ({ trackEvent: vi.fn() }));

import { getIps } from "@/lib/client";
import { PolicyStage } from "@/components/plan/PolicyStage";

const plan: any = {
  id: 7,
  name: "Portfolio decision",
  stage: "tracking",
  account_id: null,
  residence: "us",
  base_currency: "USD",
  position: { total_value: 100_000, holding_count: 1, holdings: [], unpriced: [] },
  target: {
    name: "Current portfolio mix (preserved)",
    weights: { global_equity: 1 },
    position_targets: { META: 0.15 },
    source: "lab_mix",
  },
  rationale: "Target selected for route pricing.",
  created_at: "2026-09-01",
  updated_at: "2026-09-01",
};

const routeChoice: any = {
  id: "sale-now",
  kind: "sale",
  years: 1,
  label: "All at once",
  totalCost: 109,
  estimatedTax: 99,
  transactionCost: 10,
  exposureNote: "Immediate reduction",
  selectedAt: "2026-10-01T00:00:00.000Z",
};

const decisionImpact: any = {
  symbol: "META",
  currentWeight: 0.255,
  targetWeight: 0.15,
  targetSelected: true,
  portfolioValue: 100_000,
  evidence: { label: "Evidence", detail: "Evidence detail", tone: "good" },
  hidden: { themeTopHoldings: [], correlatedNames: [] },
  replacement: { mode: "de_risk", label: "Reduce risk", read: "Keep the mix", tone: "good" },
  replacementScenarios: [],
  dataGaps: [],
};

describe("PolicyStage", () => {
  beforeEach(() => {
    vi.mocked(getIps).mockReset();
  });

  it("does not erase an active decision draft when saved policy hydration finishes late", async () => {
    let resolveIps: (value: null) => void = () => undefined;
    vi.mocked(getIps).mockReturnValue(new Promise((resolve) => {
      resolveIps = resolve;
    }) as any);
    const user = userEvent.setup();

    render(
      <PolicyStage
        plan={plan}
        onSaved={vi.fn()}
        routeChoice={routeChoice}
        decisionImpact={decisionImpact}
      />,
    );

    const rationale = screen.getByLabelText("Decision rationale");
    await user.type(rationale, "Keep META below 15% so one company cannot dominate the portfolio.");
    await user.click(screen.getByRole("button", { name: "META rises above 18% of the portfolio." }));

    await act(async () => {
      resolveIps(null);
    });

    expect(getIps).toHaveBeenCalled();
    expect(rationale).toHaveValue("Keep META below 15% so one company cannot dominate the portfolio.");
    expect(screen.getByRole("button", { name: "Save decision" })).toBeEnabled();
    expect(screen.getByText("Ready to save and monitor.")).toBeTruthy();
  });
});
