/**
 * The hero carries no Dawo verdict.
 *
 * Driver-model plan, Phase 0 (2026-09-05), decision 1: the Lead Analyst
 * retires from the user path outright. The product is a second opinion that
 * shows what the price needs to be true and lets the user author the belief;
 * a verdict card at the top of the page is a first opinion competing with
 * that authorship. Measured, the verdict was a coin flip against SPY and a
 * stated conviction of 70 had earned about 43.
 *
 * This is a source guard, like BlendRetired: deleting a JSX branch never
 * fails a type check, so the retirement is asserted on the file text. If a
 * later change reintroduces one of these into the hero, this fails and the
 * author has to argue with the plan rather than with a missing import.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "fs";
import { join } from "path";

const src = (p: string) => readFileSync(join(process.cwd(), "src", p), "utf8");

const RETIRED = ["DawoCallCard", "StaleVerdictBanner", "ViewGauge", "verdictFromUpside"];

describe("the symbol hero", () => {
  const hero = src("components/symbol/hero/SymbolHero.tsx");
  for (const name of RETIRED) {
    it(`does not render or import ${name}`, () => {
      expect(hero).not.toContain(`<${name}`);
      expect(hero).not.toContain(`from "./${name}"`);
    });
  }
  it("keeps the Street's number as context, not as a verdict", () => {
    expect(hero).toContain("<StreetConsensusCard");
  });
});

describe("the symbol page", () => {
  const page = src("components/symbol/SymbolPage.tsx");
  it("does not mount the verdict card outside the hero either", () => {
    expect(page).not.toContain("DawoCallCard");
  });
});
