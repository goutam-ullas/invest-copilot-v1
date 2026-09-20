/**
 * The symbol page is a consultation (driver-model plan, Phase 4).
 *
 * Source guards, like BlendRetired and VerdictRetiredFromHero: a deleted JSX
 * branch never fails a type check, so the page's shape is asserted on text.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "fs";
import { join } from "path";

const src = (p: string) => readFileSync(join(process.cwd(), "src", p), "utf8");
const QUESTIONS = ["overview", "needs", "breaks", "view", "watch", "record", "work"];

describe("the rail", () => {
  const rail = src("components/symbol/SectionRail.tsx");
  it("is the seven questions, in order", () => {
    const ids = [...rail.matchAll(/\{ id: "([a-z]+)", label: "([^"]+)" \}/g)].map((m) => m[1]);
    expect(ids).toEqual(QUESTIONS);
    expect(rail).toContain('label: "What the price needs"');
  });
});

describe("the consultation blocks", () => {
  const blocks = src("components/symbol/consult/blocks.tsx");
  for (const id of QUESTIONS) {
    it(`anchor "${id}" exists for the scroll-spy`, () => {
      expect(blocks.includes(`id="${id}"`) || src("components/symbol/SymbolPage.tsx").includes(`data-rail-section="${id}"`)).toBe(true);
    });
  }
  it("never renders a verdict word as a label", () => {
    for (const w of ["DAWO'S VIEW", "12-mo target", "UNDERVALUED", "OVERVALUED", "conviction score"]) {
      expect(blocks).not.toContain(w);
    }
  });
  it("presents v2 bull and bear weighting as colored side-by-side case columns", () => {
    expect(blocks).toContain('data-testid="case-weighting-columns"');
    expect(blocks).toContain('className="caseColumns"');
    expect(blocks).toContain('className="caseColumn"');
    expect(blocks).toContain('data-testid={`case-column-${id}`}');
    expect(blocks).toMatch(/cs\.bear_weighting[\s\S]*<CaseColumn head="Bear case"[\s\S]*tone="var\(--tone-bad\)"/);
    expect(blocks).toMatch(/cs\.bull_weighting[\s\S]*<CaseColumn head="Bull case"[\s\S]*tone="var\(--tone-good\)"/);
    expect(blocks).not.toContain("<b>Bear weighting.</b>");
    expect(blocks).not.toContain("<b>Bull weighting.</b>");
    expect(blocks).not.toContain("Written for an earlier read");
  });
});

describe("the symbol page", () => {
  const page = src("components/symbol/SymbolPage.tsx");
  const consultation = src("components/symbol/consult/ConsultationPage.tsx");
  const blocks = src("components/symbol/consult/blocks.tsx");
  it("mounts the consultation in the brief", () => {
    expect(page).toContain("<ConsultationPage");
    expect(page).toContain('import { ConsultationPage } from "./consult/ConsultationPage"');
  });
  it("surfaces read proof before the user is asked to act on the read", () => {
    expect(consultation).toContain("ReadProofStrip");
    expect(consultation.indexOf("<ReadProofStrip")).toBeLessThan(consultation.indexOf("<DecisionPaths"));
    expect(blocks).toContain('data-testid="read-proof-strip"');
    expect(blocks).toContain("Integrity gate");
    expect(blocks).toContain("Source coverage");
    expect(blocks).toContain("Ledger");
    expect(blocks).toContain('href="/methodology"');
  });
  for (const retired of ["ImpliedExpectations", "ScenariosTab", "DawoCallCard", "ViewGauge", "verdictFromUpside", "AnalystVoiceLede", "RequiredPathLede", "YourViewCard"]) {
    it(`does not import ${retired}`, () => {
      expect(page).not.toMatch(new RegExp(`import[^;]*\\b${retired}\\b[^;]*from`));
    });
  }
});

describe("the lab", () => {
  const lab = src("components/symbol/lab/IdeaLab.tsx");
  it("shows fair-value tiles, not call cards, and derives no verdict word", () => {
    expect(lab).toContain("<FairValueTile");
    expect(lab).not.toMatch(/import[^;]*\bDawoCallCard\b[^;]*from/);
    expect(lab).not.toMatch(/import[^;]*\bverdictFromUpside\b[^;]*from/);
  });
});
