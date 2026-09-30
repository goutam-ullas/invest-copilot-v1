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
      priceNeedsStatus: "usable",
      userValues: { data_center_revenue: 0.45 },
    });
    window.removeEventListener(PLAN_DECISION_INTENT_EVENT, listener);
  });

  it("marks a legacy extreme solve as outside the model range", () => {
    requestPlanDecisionFocus({
      symbol: "AVGO",
      action: "watch",
      source: "symbol_decision_path",
      held: true,
      currentWeight: 0.04,
      currentWeightPct: 4,
      driverId: "ai_revenue",
      driverLabel: "AI revenue",
      unit: "pct",
      priceNeeds: 89_742.42,
      trend: 0.3,
      lastPrint: 0.2,
      userValues: {},
      createdAt: "2026-09-21T00:00:00.000Z",
    });

    expect(getPlanDecisionIntent()?.priceNeedsStatus).toBe("outside_model_range");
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
