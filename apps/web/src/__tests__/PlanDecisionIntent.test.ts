import { describe, expect, it, beforeEach, vi } from "vitest";
import {
  getPlanDecisionIntent,
  clearPlanDecisionIntent,
  requestPlanDecisionFocus,
  PLAN_DECISION_INTENT_EVENT,
} from "@/lib/planDecisionIntent";

describe("plan decision intent handoff", () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it("stores a normalized symbol decision intent and emits a wake event", () => {
    const listener = vi.fn();
    window.addEventListener(PLAN_DECISION_INTENT_EVENT, listener);
    requestPlanDecisionFocus({
      symbol: "nvda",
      action: "trim",
      source: "symbol_decision_path",
      held: true,
      currentWeight: 0.057,
      currentWeightPct: 5.7,
      driverId: "data_center_revenue",
      driverLabel: "Data Center Revenue",
      unit: "pct",
      priceNeeds: 0.46,
      trend: 0.4,
      lastPrint: 1.17,
      userValues: { data_center_revenue: 0.45, bad: Number.NaN },
      createdAt: "2026-09-21T00:00:00.000Z",
    });

    expect(listener).toHaveBeenCalledTimes(1);
    expect(getPlanDecisionIntent()).toMatchObject({
      symbol: "NVDA",
      action: "trim",
      held: true,
      userValues: { data_center_revenue: 0.45 },
    });
    window.removeEventListener(PLAN_DECISION_INTENT_EVENT, listener);
  });

  it("clears the stored intent", () => {
    requestPlanDecisionFocus({
      symbol: "MSFT",
      action: "add",
      source: "symbol_decision_path",
      held: true,
      currentWeight: null,
      currentWeightPct: null,
      driverId: null,
      driverLabel: null,
      unit: null,
      priceNeeds: null,
      trend: null,
      lastPrint: null,
      userValues: {},
      createdAt: "2026-09-21T00:00:00.000Z",
    });
    clearPlanDecisionIntent();
    expect(getPlanDecisionIntent()).toBeNull();
  });
});
