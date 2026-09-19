/** The methodology page must describe the read a visitor sees (the driver-model
 *  consultation) before the engine's internal forward track, and its metadata
 *  must not sell the retired verdict. */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const PAGE = readFileSync(join(__dirname, "..", "app", "methodology", "page.tsx"), "utf8");
const LAYOUT = readFileSync(join(__dirname, "..", "app", "methodology", "layout.tsx"), "utf8");
const READ = readFileSync(join(__dirname, "..", "components", "track-record", "HowAReadIsMade.tsx"), "utf8");

describe("the methodology page", () => {
  it("leads with how a read is made, then the forward track", () => {
    const a = PAGE.indexOf("<HowAReadIsMade />");
    const b = PAGE.indexOf("<LeadAnalystProcess />");
    expect(a).toBeGreaterThan(-1);
    expect(b).toBeGreaterThan(a);
    expect(PAGE).toContain("The engine&apos;s forward track");
    expect(PAGE).toContain("point-in-time");
    expect(PAGE).toContain("retrospective replay");
    expect(PAGE).not.toContain("Every verdict is scored");
  });
  it("separates sourced inputs from model outputs and carries no verdict", () => {
    const low = READ.toLowerCase();
    expect(low).toContain("reported figures in the table");
    expect(low).toContain("model outputs rather than reported prints");
    expect(low).toContain("no verdict");
    for (const w of ["fair-value", "price target", "bear/base/bull"]) expect(low).not.toContain(w);
  });
  it("metadata describes the read", () => {
    expect(LAYOUT).toContain("How a Read Is Made");
    expect(LAYOUT).not.toContain("conviction calibration");
  });
});
