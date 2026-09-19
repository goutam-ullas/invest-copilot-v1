/** Research-only posture (trust pass week two): the visitor-facing surfaces
 *  state a figure and a consequence, never an action. The phrases below were
 *  live on 2026-09-10 and are the ones an adversarial review quoted. */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const FILES = [
  "components/landing/LandingPage.tsx",
  "components/plan/CostToReduce.tsx",
  "components/plan/PositionHeadline.tsx",
  "components/chat/EmptyState.tsx",
  "components/chat/PortfolioDiagnosticCards.tsx",
  "components/artifacts/PortfolioReviewCard.tsx",
  "components/artifacts/BrokerConnectCard.tsx",
  "components/actions/ActionsPanel.tsx",
  "app/components/UpgradeGate.tsx",
  "app/privacy/page.tsx",
  "app/terms/page.tsx",
  "app/trust/page.tsx",
  "components/screens/PortfolioScreen.tsx",
  "components/symbol/consult/expectations.tsx",
  "components/symbol/hero/DawoCallCard.tsx",
  "components/symbol/hero/verdictFromUpside.ts",
  "components/shared/CompareTable.tsx",
  "lib/productContract.ts",
];
const BANNED = [
  /fix(ing|ed)? it\b/i,
  /tax-minimi[sz]ing/i,
  /we recommend/i,
  /Dawo recommends/i,
  /best move/i,
  /suggested (actions|next steps)/i,
  /if you act/i,
  /what to do about it/i,
  /AI-powered recommendations/i,
  /personalized recommendations/i,
  /strategy recommendations/i,
  /TRADE EXECUTION PLAN/i,
  /Most advisors recommend/i,
  /Plaid \/ Schwab/i,
  /tax-aware path/i,
  /plan you meant to build/i,
  /\bBuying \$/,
];

/** Strip comments: a comment may document the old phrasing it replaced. */
const strip = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

describe("research-only copy", () => {
  it.each(FILES)("%s states figures, not actions", (rel) => {
    const src = strip(readFileSync(join(__dirname, "..", rel), "utf8"));
    for (const re of BANNED) expect(src, `${rel} matches ${re}`).not.toMatch(re);
  });

  it("keeps mobile prompt copy on the current product contract", () => {
    const mobileChat = strip(readFileSync(join(process.cwd(), "..", "mobile", "src", "app", "chat", "index.tsx"), "utf8"));
    const mobileDrawer = strip(readFileSync(join(process.cwd(), "..", "mobile", "src", "app", "(drawer)", "_layout.tsx"), "utf8"));
    const mobileAllocator = strip(readFileSync(join(process.cwd(), "..", "mobile", "src", "app", "allocate.tsx"), "utf8"));
    for (const re of [/overvalued/i, /undervalued/i, /What should I do next/i]) {
      expect(mobileChat, `mobile chat matches ${re}`).not.toMatch(re);
    }
    expect(mobileChat).toContain("model-implied gap");
    expect(mobileChat).toContain("sourced rationale");
    expect(mobileDrawer).toContain("Research paths");
    expect(mobileAllocator).toContain("new cash you want to test");
    expect(mobileAllocator).not.toMatch(/suggests where|where to deploy cash|No suggestions/i);
  });
});
