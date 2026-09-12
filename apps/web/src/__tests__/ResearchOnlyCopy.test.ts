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
  "app/components/UpgradeGate.tsx",
  "components/screens/PortfolioScreen.tsx",
  "components/symbol/consult/expectations.tsx",
];
const BANNED = [/fix(ing|ed)? it\b/i, /tax-minimi[sz]ing/i, /we recommend/i, /best move/i, /suggested (actions|next steps)/i, /if you act/i, /what to do about it/i, /AI-powered recommendations/i, /\bBuying \$/];

/** Strip comments: a comment may document the old phrasing it replaced. */
const strip = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

describe("research-only copy", () => {
  it.each(FILES)("%s states figures, not actions", (rel) => {
    const src = strip(readFileSync(join(__dirname, "..", rel), "utf8"));
    for (const re of BANNED) expect(src, `${rel} matches ${re}`).not.toMatch(re);
  });
});
