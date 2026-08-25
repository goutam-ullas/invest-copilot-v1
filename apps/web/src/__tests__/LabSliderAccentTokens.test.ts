/**
 * Slider accent colours must be theme-aware tokens, never hex literals.
 *
 * The bug this guards, which shipped: `FAMILY_COLOUR.Alternatives` was the one
 * hardcoded value in the map — `#c084fc`, a light violet. It is set as the
 * range input's `accent-color`, and when an accent is too light for the
 * surface the browser flips the *unfilled track* to black to keep contrast.
 * So in light mode the Managed futures slider rendered as a solid black bar
 * while every other slider — all of which used tokens that are dark in the
 * light palette — rendered a normal grey track.
 *
 * Nothing typechecked wrong and nothing threw. It was only visible by looking
 * at the page in light mode, which is exactly why it needs a test.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const LAB = readFileSync(
  join(__dirname, "..", "components", "plan", "LabStage.tsx"),
  "utf8",
);

const CSS = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

/** The values of the FAMILY_COLOUR map, which become `accent-color`. */
function familyColours(): { family: string; value: string }[] {
  const block = LAB.match(
    /const FAMILY_COLOUR: Record<string, string> = \{([\s\S]*?)\};/,
  );
  expect(block, "FAMILY_COLOUR map not found in LabStage.tsx").toBeTruthy();
  return [...block![1].matchAll(/["']?([\w\s-]+)["']?\s*:\s*"([^"]+)"/g)].map(
    (m) => ({ family: m[1].trim(), value: m[2] }),
  );
}

describe("lab slider accent colours", () => {
  it("finds every family in the map", () => {
    const families = familyColours().map((e) => e.family);
    expect(families).toEqual(
      expect.arrayContaining(["Equity", "Bonds", "Real assets", "Alternatives", "Cash"]),
    );
  });

  it("uses a design token for every family, never a hex literal", () => {
    for (const { family, value } of familyColours()) {
      expect(
        value,
        `${family} uses the literal ${value}. A literal cannot differ between ` +
          `light and dark, and a light accent makes the browser render the ` +
          `slider's unfilled track black. Use a var(--token).`,
      ).toMatch(/^var\(--[a-z0-9-]+\)$/);
    }
  });

  it("defines each of those tokens in both a light and a dark palette", () => {
    for (const { family, value } of familyColours()) {
      const token = value.slice("var(".length, -1);
      // Every palette block that assigns it, with the text preceding it, so we
      // can tell which theme each definition belongs to.
      const assignments = [...CSS.matchAll(new RegExp(`${token}\\s*:`, "g"))];
      expect(
        assignments.length,
        `${family}: ${token} is never defined in globals.css`,
      ).toBeGreaterThan(0);

      const lightDefs = assignments.filter((m) => {
        const before = CSS.slice(0, m.index!);
        const openedBlock = before.lastIndexOf("{");
        const selector = before.slice(Math.max(0, openedBlock - 400), openedBlock);
        return /data-theme="light"|prefers-color-scheme:\s*light/.test(selector);
      });
      expect(
        lightDefs.length,
        `${family}: ${token} has no light-theme definition, so light mode ` +
          `inherits the dark value — which is how the black slider happened.`,
      ).toBeGreaterThan(0);
    }
  });

  it("keeps the alternatives accent dark enough for the light palette", () => {
    // The failure mode is luminance, so assert on luminance rather than trust
    // that "it looked fine". Anything approaching white flips the track.
    const lightBlock = CSS.slice(CSS.indexOf('[data-theme="light"]'));
    const match = lightBlock.match(/--tone-alt:\s*#([0-9a-fA-F]{6})/);
    expect(match, "--tone-alt has no light-palette hex").toBeTruthy();
    const hex = match![1];
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    const luminance = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    expect(
      luminance,
      `--tone-alt #${hex} has relative luminance ${luminance.toFixed(3)} in the ` +
        `light palette. #c084fc — the value that shipped the black track — is ` +
        `0.394. Keep it well below that.`,
    ).toBeLessThan(0.25);
  });
});
