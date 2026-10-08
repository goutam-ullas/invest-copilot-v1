import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { buildWorkspaceOrganization } from "@/lib/workspaceOrganizer";

function source(path: string): string {
  return readFileSync(join(__dirname, "..", ...path.split("/")), "utf8");
}

const portfolio = source("components/screens/PortfolioScreen.tsx");
const plan = source("components/screens/PlanScreen.tsx");
const performance = source("components/portfolio/PerformanceSection.tsx");
const findings = source("components/screens/AnalysisTerminal.tsx");
const decisionBrief = source("components/plan/DecisionBrief.tsx");
const decisionImpact = source("components/plan/DecisionImpactPanel.tsx");
const appCss = source("app/app.css");
const designTokens = source("components/ds/tokens.ts");

describe("Phase 6 product surface", () => {
  it("leads with dollars while keeping ratios and diagnostics behind detail views", () => {
    expect(portfolio).toContain('className="portfolioActiveDecisionSummary"');
    expect(portfolio).toContain("Capital affected");
    expect(portfolio).toContain('className="portfolioPriorityEvidenceStack"');
    expect(portfolio).toContain("Why Dawo prioritised it");
    expect(portfolio).not.toContain(">What matters</h2>");
    expect(performance).toContain('className="portfolioPerformanceImpact"');
    expect(performance).toContain("Period change");
    expect(performance).toContain('className="portfolioMeasurementDetails portfolioPerformanceDetails"');
    expect(performance).toContain("Performance detail");
  });

  it("makes three decisions dominant and moves the remainder into supporting context", () => {
    expect(portfolio).toContain("const priorityCandidates = candidates.slice(0, 3)");
    expect(portfolio).toContain("const reviewCandidates = candidates.slice(3)");
    expect(portfolio).toContain("Top portfolio insights");
    expect(plan).toContain("function DecisionPrioritySwitcher");
    expect(plan).toContain('aria-label="Choose a portfolio decision"');
    expect(plan).toContain('className="planDecisionSwitcherTrack"');
    expect(plan).not.toContain("planDecisionSwitcherSelect");
    expect(plan).not.toContain("function DecisionQueue");
    expect(plan).not.toContain("Review queue");
    expect(portfolio).toContain("More portfolio context");
    expect(portfolio).toContain("addDecisionCandidateToReview");
    expect(portfolio).toContain("addWealthReviewItem");
    expect(portfolio).toContain("Add to next review");
    expect(portfolio).toContain("In next review");
  });

  it("separates action from information and uses direct decision language", () => {
    expect(findings).toContain("const needsAttention");
    expect(findings).toContain("Interesting information");
    expect(findings).toContain("Worth inspecting");
    expect(decisionImpact).not.toContain("Save readiness");
    expect(decisionImpact).toContain('label: "Decision record"');
    expect(decisionBrief).not.toContain("Not chosen yet");
    expect(decisionBrief).toContain("Choose a position or portfolio mix");
  });

  it("puts portfolio dollars first in every ranked decision", () => {
    const workspace = buildWorkspaceOrganization({
      totalValue: 100_000,
      holdings: [
        { symbol: "META", mkt_value: 40_000, current_weight: 40 },
        { symbol: "MSFT", mkt_value: 35_000, current_weight: 35 },
        { symbol: "AAPL", mkt_value: 25_000, current_weight: 25 },
      ] as any,
    });

    const meta = workspace.decisions.candidates.find((candidate) => candidate.id === "single:META");
    expect(meta?.dollarValue).toBe(40_000);
    expect(meta?.evidence[0]).toEqual(expect.objectContaining({ label: "Position value", value: "$40.0K" }));
  });

  it("keeps the workspace warm, visually quiet, and tool-first", () => {
    expect(appCss).toContain("Workspace refinement v3: quiet, tool-first application surface");
    expect(appCss).toContain("background-image: none !important");
    expect(appCss).toContain("--workspace-canvas: #f5f1e9");
    expect(appCss).toContain("--workspace-panel: #fdfcf8");
    expect(appCss).toContain("--workspace-raised: #fbf8f1");
    expect(appCss).toContain("--workspace-primary: #181410");
    expect(appCss).toContain("--accent: #1577c2");
    expect(appCss).toContain("box-shadow: inset 3px 0 0 var(--accent)");
    expect(appCss).toContain(".portfolioDecisionInboxKicker");
    expect(appCss).toContain("text-transform: none");
    expect(designTokens).toContain('textTransform: "none"');
    expect(designTokens).toContain("card: 8");
  });

  it("keeps cluster decisions out of the single-name META fallback", () => {
    expect(plan).toContain('if (candidate && candidate.type !== "single_name") return null;');
    expect(plan).toContain('const decisionTaxCostMap = isPortfolioScopeDecision ? null : taxCostMap;');
    expect(plan).toContain('available: decisionTaxCostMap?.ok === true');
    expect(plan).toContain('if (selectedDecisionCandidateId && !insightsReady) return null;');
    expect(plan).toContain("The decision queue is portfolio-wide, just like the Portfolio tab.");
    expect(plan).toContain("portfolioXray().catch(() => null)");
    expect(plan).toContain("portfolioEnrichedHoldings().catch(() => null)");
    expect(plan).toContain('() => awaitingSelectedDecision');
    expect(plan).toContain('{!activeDecisionCandidate && !taxMapFirstMode && !awaitingSelectedDecision && (');
    expect(plan).toContain('title: `${candidate.title} is a combined exposure across');
    expect(plan).toContain("<DecisionFocusWorkspace");
    expect(plan).toContain("How strong is the evidence?");
    expect(plan).toContain("Tax and trading cost are priced after you choose what should change");
    expect(plan).toContain('"Choose cluster size"');
    expect(plan).toContain("unrelated holdings stay outside this decision");
    expect(plan).toContain('setReplacementMode("custom_mix")');
    expect(plan).not.toContain("not a META sizing decision");
    expect(portfolio).toContain("rememberDecisionWorkspace({");
    expect(portfolio).toContain("targetKind: candidate.targetKind");
    expect(decisionBrief).toContain('label: portfolioScope ? "Combined drawdown impact" : "Position drawdown impact"');
    expect(decisionBrief).toContain('detail: portfolioScope ? "If the combined exposure fell 30%"');
    expect(decisionBrief).toContain('value: "Priced after target"');
    expect(decisionBrief).toContain("Next: choose the target mix");
    expect(decisionBrief).toContain("Shape target mix");
  });
});
