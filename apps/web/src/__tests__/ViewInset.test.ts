/**
 * Every view's header must start at the same distance from the left edge.
 *
 * The bug this guards: Portfolio, Plan, Research and Today each set their own
 * horizontal gutter, so the four headers began at three different x positions —
 * 16px for Today and Portfolio, 16px-but-left-aligned-at-1100 for Plan, and
 * Research at 28px on desktop, 10px at 768 and 2px at 640 while also being
 * centred, so it was the only one whose start moved with the window width.
 *
 * Four screens each owning a number that has to match is a promise nobody can
 * keep. It is one token now, and this fails if any of them takes it back.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const CSS = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");
const src = (...p: string[]) => readFileSync(join(__dirname, "..", ...p), "utf8");

describe("view header alignment", () => {
  it("defines the inset once", () => {
    expect(CSS).toMatch(/:root \{ --view-inset: \d+px; \}/);
  });

  it("uses the token for Today's header", () => {
    expect(CSS).toMatch(/\.viewHeader \{[^}]*padding: 8px var\(--view-inset\)/);
  });

  it("uses the token for Portfolio's header", () => {
    expect(CSS).toMatch(/\.portfolioTabRow \{[^}]*padding: 8px var\(--view-inset\)/);
  });

  it("uses the token for Research's gutter", () => {
    expect(CSS).toMatch(/\.opportunitiesScreenRoot \{ padding-left: var\(--view-inset\)/);
  });

  it("uses the token for Plan's frame", () => {
    expect(src("components", "screens", "PlanScreen.tsx"))
      .toMatch(/padding: "0 var\(--view-inset\) 16px"/);
  });

  it("lets no screen hardcode a competing gutter", () => {
    /* Bounded with `[^}]*` rather than `[\s\S]*?` — the lazy version walks past
       the closing brace and matches a padding from an unrelated rule further
       down the file, which made this assertion fire on a file that was fine. */
    /* Research used to carry 28 / 10 / 2 of its own. A literal here beats the
       token and puts one screen back out of line with the other three. */
    expect(CSS).not.toMatch(/\.opportunitiesScreenRoot \{ padding-left: \d+px/);
    expect(CSS).not.toMatch(/\.viewHeader \{[^}]*padding: 8px \d+px/);
    expect(CSS).not.toMatch(/\.portfolioTabRow \{[^}]*padding: 8px \d+px/);
  });

  it("narrows every view together rather than one at a time", () => {
    /* The mobile tightening Research had is now a change to the token, so at
       375px all four move in step instead of Research moving alone. */
    const narrowed = [...CSS.matchAll(/@media \(max-width: \d+px\) \{ :root \{ --view-inset: \d+px; \} \}/g)];
    expect(narrowed.length).toBeGreaterThan(0);
  });

  it("keeps Research from being the only centred one", () => {
    /* `margin: 0 auto` made its start drift right as the window grew, which no
       other view did. */
    const root = src("components", "screens", "OpportunitiesScreen.tsx");
    const style = root.slice(root.indexOf("opportunitiesScreenRoot"), root.indexOf("opportunitiesScreenRoot") + 400);
    expect(style).not.toMatch(/margin: "0 auto"/);
  });
});
