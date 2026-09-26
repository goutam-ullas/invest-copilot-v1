import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import {
  SAVED_REVISIT_TRIGGERS_KEY,
  calculateManualConcentrationCheck,
  classifySavedRevisitTriggers,
  readSavedRevisitTriggers,
} from "@/lib/manualConcentration";

const trackEvent = vi.fn();

vi.mock("@/providers/PostHogProvider", () => ({
  trackEvent: (...args: unknown[]) => trackEvent(...args),
}));

function installStorage(name: "localStorage" | "sessionStorage") {
  const store = new Map<string, string>();
  Object.defineProperty(window, name, {
    configurable: true,
    value: {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, String(value)),
      removeItem: (key: string) => store.delete(key),
      clear: () => store.clear(),
    },
  });
}

describe("manual concentration check", () => {
  beforeEach(() => {
    installStorage("localStorage");
    installStorage("sessionStorage");
    window.localStorage.clear();
    window.sessionStorage.clear();
    trackEvent.mockReset();
  });

  it("calculates true exposure, amount above target, tax drag and net moved", () => {
    const result = calculateManualConcentrationCheck({
      mode: "rsu",
      symbol: "acme",
      portfolioValue: 420000,
      directPositionValue: 92000,
      unvestedGrantValue: 69000,
      fundLookthroughValue: 13000,
      costBasis: 57500,
      shortTermValue: 18000,
      targetWeightPct: 15,
      estimatedTaxRatePct: 24,
    });

    expect(result.symbol).toBe("ACME");
    expect(result.allInValue).toBe(174000);
    expect(result.exposurePct).toBeCloseTo(41.43, 2);
    expect(result.amountAboveTarget).toBe(111000);
    expect(result.sellableNow).toBe(92000);
    expect(result.estimatedRealizedGain).toBe(34500);
    expect(result.estimatedTax).toBe(8280);
    expect(result.netMovedAfterTax).toBe(83720);
    expect(result.status).toBe("map_now");
  });

  it("persists a saved revisit trigger from the form", async () => {
    const user = userEvent.setup();
    render(<ManualConcentrationCheck />);

    await user.click(screen.getByText("Add what should bring this decision back"));
    await user.click(screen.getByRole("button", { name: /save trigger/i }));

    const saved = readSavedRevisitTriggers(window.localStorage);
    expect(saved).toHaveLength(1);
    expect(saved[0]).toMatchObject({
      symbol: "ACME",
      kind: "vest_date",
      label: "Vest date",
      source: "manual_check",
    });
    expect(window.localStorage.getItem(SAVED_REVISIT_TRIGGERS_KEY)).toContain("ACME");
    expect(screen.getByText("Saved to revisit triggers")).toBeTruthy();
    expect(trackEvent).toHaveBeenCalledWith("manual_revisit_trigger_saved", expect.objectContaining({ symbol: "ACME" }));
  });

  it("uses app-native actions inside the authenticated app", async () => {
    const user = userEvent.setup();
    const onOpenTaxCostMap = vi.fn();
    const onUseData = vi.fn();
    const onCompleted = vi.fn();
    window.addEventListener("dawo-manual-check-completed", onCompleted);

    render(
      <ManualConcentrationCheck
        variant="app"
        onOpenTaxCostMap={onOpenTaxCostMap}
        onUseData={onUseData}
      />,
    );

    await user.click(screen.getByRole("button", { name: /open tax-cost map/i }));
    expect(onOpenTaxCostMap).toHaveBeenCalledOnce();
    expect(window.sessionStorage.getItem("dawo_manual_check_result")).toContain("ACME");
    expect(onCompleted).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /import my data/i }));
    expect(onUseData).toHaveBeenCalledOnce();

    window.removeEventListener("dawo-manual-check-completed", onCompleted);
  });

  it("classifies saved revisit triggers as due, upcoming, or watching", () => {
    const today = new Date("2026-09-22T12:00:00Z");
    const triggers = classifySavedRevisitTriggers([
      {
        id: "watch",
        symbol: "MSFT",
        kind: "driver_print",
        label: "Driver print",
        date: null,
        note: "Watch cloud growth.",
        exposurePct: 12,
        targetWeightPct: 15,
        createdAt: "2026-09-20T00:00:00.000Z",
        source: "manual_check",
      },
      {
        id: "due",
        symbol: "ACME",
        kind: "vest_date",
        label: "Vest date",
        date: "2026-09-20",
        note: "Next vest.",
        exposurePct: 41.5,
        targetWeightPct: 15,
        createdAt: "2026-09-21T00:00:00.000Z",
        source: "manual_check",
      },
      {
        id: "soon",
        symbol: "NVDA",
        kind: "long_term_date",
        label: "Long-term date",
        date: "2026-10-02",
        note: "Lot date.",
        exposurePct: 18,
        targetWeightPct: 15,
        createdAt: "2026-09-19T00:00:00.000Z",
        source: "manual_check",
      },
    ], today);

    expect(triggers.map((trigger) => [trigger.id, trigger.state, trigger.timingLabel])).toEqual([
      ["due", "due", "2d overdue"],
      ["soon", "upcoming", "in 10d"],
      ["watch", "watching", "No date set"],
    ]);
  });
});
