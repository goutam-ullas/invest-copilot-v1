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

  it("keeps a multi-name cluster as portfolio scope instead of inventing a primary ticker", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({
      candidateId: "cluster:high-growth",
      candidateType: "theme_cluster",
      title: "High Growth · 42%",
      symbols: ["TSM", "MSFT", "NVDA"],
      symbol: null,
      action: "reshape",
      currentWeight: 0.42,
    }, storage);

    expect(readDecisionWorkspace(storage)).toMatchObject({
      candidateId: "cluster:high-growth",
      targetKind: "cluster",
      symbol: null,
      symbols: ["TSM", "MSFT", "NVDA"],
      action: "reshape",
      currentWeight: 0.42,
    });
  });

  it("infers cluster scope for older portfolio handoffs that predate targetKind", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({
      candidateId: "cluster:growth-style",
      candidateType: "theme_cluster",
      symbols: ["TSM", "MSFT", "NVDA", "AVGO"],
      symbol: null,
    }, storage);

    expect(readDecisionWorkspace(storage)).toMatchObject({
      candidateId: "cluster:growth-style",
      targetKind: "cluster",
      symbol: null,
      symbols: ["TSM", "MSFT", "NVDA", "AVGO"],
    });
  });

  it("keeps a one-name risk driver at portfolio scope", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({
      candidateId: "risk:beta",
      candidateType: "risk_driver",
      title: "Equity beta",
      symbols: ["META"],
      symbol: null,
      action: "reshape",
    }, storage);

    expect(readDecisionWorkspace(storage)).toMatchObject({
      candidateId: "risk:beta",
      symbol: null,
      symbols: ["META"],
      action: "reshape",
    });
  });

  it("clears the draft when the sample decision is reset", () => {
    const storage = memoryStorage();
    rememberDecisionWorkspace({ candidateId: "single:META", symbol: "META" }, storage);
    clearDecisionWorkspace(storage);
    expect(readDecisionWorkspace(storage)).toBeNull();
  });
});
