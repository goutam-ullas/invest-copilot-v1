/**
 * The headline stops being a blend.
 *
 * `expected_price` was the probability-weighted average across bull/base/bear
 * of a number that was itself a weighted blend of DCF + Forward P/E +
 * consensus + peer. Neither weighting had a stated basis, and the blend
 * measured roughly three times the error of the components it averaged. The
 * card called it "Blended fair value"; the football field showed it as one
 * aggregate bar, which hid the disagreement that chart exists to show.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "fs";
import { join } from "path";

const src = (p: string) => readFileSync(join(process.cwd(), "src", p), "utf8");

describe("the hero headline", () => {
  const hero = src("components/symbol/hero/SymbolHero.tsx");

  it("prefers the single-method base case over the probability-weighted point", () => {
    expect(hero).toContain("const headlineTarget: number | null = targetBase ?? expectedPrice");
    expect(hero).not.toContain("const headlineTarget: number | null = expectedPrice ?? targetBase");
  });

  it("only calls the headline blended when it fell back to a legacy row", () => {
    expect(hero).toContain(
      "const headlineIsProbWeighted: boolean = targetBase == null && expectedPrice != null"
    );
  });

  it("passes the method and the cross-method range to the card", () => {
    expect(hero).toContain("primaryMethod={primaryMethod}");
    expect(hero).toContain("valuationRange={valuationRange}");
    expect(hero).toContain("ck?.primary_method");
    expect(hero).toContain("ck?.valuation_range");
  });
});

describe("the call card", () => {
  const card = src("components/symbol/hero/DawoCallCard.tsx");

  it("names the method behind the base case instead of saying 'Blended'", () => {
    expect(card).toContain("Base case · ${METHOD_LABELS[primaryMethod]");
    expect(card).toContain("METHOD_LABELS");
  });

  it("shows the spread across methods beside the point", () => {
    expect(card).toContain("Our methods:");
    expect(card).toContain("valuationRange.low_method");
    expect(card).toContain("valuationRange.high_method");
  });
});

describe("the football field", () => {
  const tab = src("components/symbol/tabs/ValuationTab.tsx");

  it("draws one bar per method rather than a single aggregate span", () => {
    expect(tab).toContain("ck?.valuation_by_method?.methods");
    expect(tab).toContain('m.family === "consensus_pt"');
  });

  it("keeps the aggregate span only as a legacy fallback", () => {
    const i = tab.indexOf("Legacy rows carry no per-method breakdown");
    const j = tab.indexOf('name: "Dawo range (bull–bear)"');
    expect(i).toBeGreaterThan(-1);
    expect(j).toBeGreaterThan(i);
  });
});

describe("the tier-3 scrub", () => {
  const hook = readFileSync(
    join(process.cwd(), "src", "components/symbol/useSymbolData.ts"), "utf8");

  it("nulls the per-method prices too, not just the legacy ones", () => {
    // A split or restatement makes every stored price incomparable. The scrub
    // list predates the per-method matrix, so without these a scrubbed row
    // would null target_base and expected_price while the method breakdown
    // carried on showing pre-split figures.
    for (const key of ["valuation_by_method", "valuation_range", "primary_method"]) {
      expect(hook).toContain(`"${key}"`);
    }
  });
});

describe("Dawo vs the Street", () => {
  const cmp = readFileSync(
    join(process.cwd(), "src", "components/symbol/compare/ThreeWayCompare.tsx"), "utf8");

  it("anchors on the same base case the hero shows", () => {
    // It read `expectedPrice ?? targetBase` while the hero now reads the
    // reverse, so the card and this ladder could show two different upsides
    // for one name.
    expect(cmp).toContain("const dawoBase: number | null = targetBase ?? expectedPrice");
  });
});

describe("the verdict label", () => {
  const card = readFileSync(
    join(process.cwd(), "src", "components/symbol/hero/DawoCallCard.tsx"), "utf8");
  const hero = readFileSync(
    join(process.cwd(), "src", "components/symbol/hero/SymbolHero.tsx"), "utf8");

  it("is replaced on the surface by what our methods say about the price", () => {
    // Every one of the eight demo symbols read NEUTRAL while expected upside
    // ran from -15.8% to +42.8%. The chip now reports something with content.
    expect(card).toContain("stanceTone");
    expect(card).toContain("BELOW PRICE");
    expect(card).toContain("METHODS SPLIT");
    expect(hero).toContain("methodsVsPrice={methodsVsPrice}");
  });

  it("still falls back to the old label on legacy rows", () => {
    // Rows written before the per-method matrix have no stance to show.
    expect(card).toContain("|| viewTone(view)");
  });

  it("reads the field from either the top level or inside the matrix", () => {
    expect(hero).toContain("ck?.methods_vs_price");
    expect(hero).toContain("ck?.valuation_by_method?.methods_vs_price");
  });
});
