import React from "react";
import { beforeEach, describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RevisitTriggerCenter } from "@/components/portfolio/RevisitTriggerCenter";
import { buildPlanDecisionImpact } from "@/components/plan/PlanDecisionImpact";
import { rememberDecisionWorkspace } from "@/lib/decisionWorkspace";
import { resolveVisibleDecisionCandidate } from "@/lib/useWorkspacePreferences";
import { buildWorkspaceOrganization } from "@/lib/workspaceOrganizer";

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

describe("Phase 2 decision experience", () => {
  beforeEach(() => {
    installLocalStorage();
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  it("attributes the investor's saved view separately from Dawo research", () => {
    const workspace = buildWorkspaceOrganization({
      holdings: [{
        symbol: "META",
        mkt_value: 26_000,
        current_weight: 26,
        analyst_view_raw: "hold",
      } as any],
      totalValue: 100_000,
      concentration: {
        ok: true,
        symbol: "META",
        broker_weight: 0.26,
        combined_weight: 0.26,
        notable: true,
      },
      coverage: {
        holdings: [{ symbol: "META", view: { stance: "hold" } }],
      } as any,
    });

    const meta = workspace.decisions.candidates.find((candidate) => candidate.id === "single:META");
    expect(meta?.evidence).toContainEqual(expect.objectContaining({ label: "Your view", value: "Saved" }));
    expect(meta?.evidence).not.toContainEqual(expect.objectContaining({ label: "Research", value: "View saved" }));
  });

  it("uses complete tax lots instead of presenting a false route-data blocker", () => {
    const workspace = buildWorkspaceOrganization({
      holdings: [{
        symbol: "META",
        mkt_value: 26_000,
        current_weight: 26,
        analyst_view_raw: "hold",
      } as any],
      totalValue: 100_000,
      concentration: {
        ok: true,
        symbol: "META",
        broker_weight: 0.26,
        combined_weight: 0.26,
        notable: true,
      },
      coverage: {
        holdings: [{ symbol: "META", view: { stance: "hold" }, read: { status: "current" } }],
      } as any,
      taxLotsBySymbol: { META: { st: -1_250, lt: 8_400, count: 3 } },
    });

    const meta = workspace.decisions.candidates.find((candidate) => candidate.id === "single:META");
    expect(meta?.evidence).toContainEqual(expect.objectContaining({ label: "Route data", value: "Lots visible" }));
    expect(meta?.insight?.headline).toContain("A 30% move in META");
    expect(meta?.insight?.headline).not.toContain("lot data");
  });

  it("recognizes mapped lots even when their gains net to zero", () => {
    const workspace = buildWorkspaceOrganization({
      holdings: [{ symbol: "META", mkt_value: 26_000, analyst_view_raw: "hold" } as any],
      totalValue: 100_000,
      concentration: { symbol: "META", broker_weight: 0.26, combined_weight: 0.26 },
      coverage: { holdings: [{ symbol: "META", view: { stance: "hold" } }] } as any,
      taxLotsBySymbol: { META: { st: 0, lt: 0, count: 3 } },
    });

    const meta = workspace.decisions.candidates.find((candidate) => candidate.id === "single:META");
    expect(meta?.evidence).toContainEqual(expect.objectContaining({ label: "Route data", value: "Lots visible" }));
  });

  it("does not let a stale lower-ranked selection skip the visible priorities", () => {
    const candidates = [1, 2, 3, 4, 5].map((rank) => ({
      id: `priority-${rank}`,
      score: 100 - rank,
    })) as any;

    expect(resolveVisibleDecisionCandidate(candidates, "priority-5", null)?.id).toBe("priority-1");
    expect(resolveVisibleDecisionCandidate(candidates, "priority-2", null)?.id).toBe("priority-2");
    expect(resolveVisibleDecisionCandidate(candidates, "priority-5", "priority-5")?.id).toBe("priority-5");
  });

  it("describes missing evidence in investor language", () => {
    const impact = buildPlanDecisionImpact({
      concentration: {
        ok: true,
        symbol: "META",
        broker_weight: 0.26,
        combined_weight: 0.26,
        notable: true,
      } as any,
      targetWeight: 0.15,
      targetSelected: true,
      taxMap: null,
      seed: null,
      xray: null,
      risk: null,
      holdings: [{ symbol: "META", mkt_value: 26_000, current_weight: 26 } as any],
      coverage: null,
      replacementMode: "de_risk",
      currency: "USD",
    });

    expect(impact.dataGaps).toEqual([
      "the tax estimate is not ready",
      "related holdings have not been mapped",
      "co-movement history is unavailable",
      "no current Dawo read is attached",
    ]);
  });

  it("does not call tax an unresolved gap before a portfolio target exists", () => {
    const impact = buildPlanDecisionImpact({
      concentration: null,
      targetWeight: null,
      targetSelected: false,
      taxMap: null,
      seed: null,
      xray: { xray: {} } as any,
      risk: { available: true } as any,
      holdings: null,
      coverage: { holdings: [{ symbol: "TSM" }] } as any,
      replacementMode: "custom_mix",
      currency: "USD",
      taxRequired: false,
    });

    expect(impact.dataGaps).not.toContain("the tax estimate is not ready");
  });

  it("puts a completed decision back on the Portfolio watch surface", async () => {
    const user = userEvent.setup();
    rememberDecisionWorkspace({
      candidateId: "single:META",
      candidateType: "single_name",
      title: "META · 26%",
      question: "What position size would I still choose on purpose?",
      symbols: ["META"],
      symbol: "META",
      stage: "tracking",
      action: "reduce",
      currentWeight: 0.261,
      targetWeight: 0.15,
      hasRecord: true,
    });

    render(<RevisitTriggerCenter compact />);

    expect(await screen.findByText("1 active decision")).toBeTruthy();
    expect(screen.getByText("META decision")).toBeTruthy();
    expect(screen.getByText(/Recorded from 26\.1% to 15\.0%/)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Open decision" }));
    expect(window.location.hash).toBe("#strategy");
  });
});
