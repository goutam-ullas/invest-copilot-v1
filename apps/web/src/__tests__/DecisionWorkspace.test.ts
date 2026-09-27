import { describe, expect, it } from "vitest";
import {
  clearDecisionWorkspace,
  DECISION_WORKSPACE_KEY,
  readDecisionWorkspace,
  rememberDecisionWorkspace,
} from "@/lib/decisionWorkspace";

function memoryStorage(initial: string | null = null) {
  let value = initial;
  return {
    getItem: (key: string) => key === DECISION_WORKSPACE_KEY ? value : null,
    setItem: (key: string, next: string) => { if (key === DECISION_WORKSPACE_KEY) value = next; },
    removeItem: (key: string) => { if (key === DECISION_WORKSPACE_KEY) value = null; },
  };
}

describe("decision workspace", () => {
  it("keeps the selected decision and target across product surfaces", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({
      candidateId: "single:META",
      candidateType: "single_name",
      title: "META · 26%",
      question: "How much should still be owned on purpose?",
      symbols: ["meta"],
      symbol: "meta",
      stage: "target",
      currentWeight: 0.261,
      targetWeight: 0.15,
      action: "reduce",
      replacementMode: "diversify",
      assistantContext: {
        version: 1,
        stage: "target",
        hasTarget: true,
        candidateId: "single:META",
        symbol: "meta",
        currentWeight: 0.261,
        targetWeight: 0.15,
        research: { label: "Growth must clear the valuation bar." },
        tax: { available: false },
      },
    }, storage);

    expect(readDecisionWorkspace(storage)).toMatchObject({
      candidateId: "single:META",
      symbol: "META",
      symbols: ["META"],
      stage: "target",
      currentWeight: 0.261,
      targetWeight: 0.15,
      action: "reduce",
      assistantContext: {
        symbol: "META",
        targetWeight: 0.15,
        research: { label: "Growth must clear the valuation bar." },
        tax: { available: false },
      },
    });
  });

  it("merges progress for the same decision and resets another decision", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({ candidateId: "single:META", symbol: "META", targetWeight: 0.15 }, storage);
    rememberDecisionWorkspace({ candidateId: "single:META", stage: "path", routeYears: 2 }, storage);
    expect(readDecisionWorkspace(storage)).toMatchObject({ symbol: "META", targetWeight: 0.15, stage: "path", routeYears: 2 });

    rememberDecisionWorkspace({ candidateId: "single:NVDA", symbol: "NVDA", stage: "lab" }, storage);
    expect(readDecisionWorkspace(storage)).toMatchObject({ candidateId: "single:NVDA", symbol: "NVDA", targetWeight: null });
  });

  it("clears the draft when the sample decision is reset", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({ candidateId: "single:META", symbol: "META" }, storage);
    clearDecisionWorkspace(storage);
    expect(readDecisionWorkspace(storage)).toBeNull();
  });
});
