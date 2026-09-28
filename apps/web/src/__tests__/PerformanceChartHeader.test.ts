/**
 * The performance chart's header must render something in every state.
 *
 * The bug this guards, which shipped: the return headline was moved into the
 * header to fill the blank left half, but it was gated on the selected mode's
 * value being present. Switching to MWR without transaction history makes
 * `mwr` null, so the headline rendered nothing, the header collapsed back to
 * right-aligned controls over an empty left half — and the layout the move was
 * meant to fix reappeared on one tab click.
 *
 * A slot that disappears when its value is missing is not a layout, it is two
 * layouts, and only one of them was ever looked at. Typecheck was clean and
 * every test passed; the only way to see it was to click MWR.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SRC = readFileSync(
  join(__dirname, "..", "components", "portfolio", "PerformanceChart.tsx"),
  "utf8",
);

/** Just the headline slot — the bit that has to survive every state. */
function headline(): string {
  const start = SRC.indexOf('<div className="perfChartHeadline">');
  const end = SRC.indexOf('<div className="perfChartControls">');
  expect(start, "perfChartHeadline slot not found").toBeGreaterThan(-1);
  expect(end).toBeGreaterThan(start);
  return SRC.slice(start, end);
}

describe("performance chart header", () => {
  it("has a headline slot at all", () => {
    expect(headline().length).toBeGreaterThan(0);
  });

  it("renders a fallback when the selected return is unavailable", () => {
    const h = headline();
    // A value branch and an else branch — not a bare `&&` that can vanish.
    expect(h).toMatch(/selectedReturn != null \?/);
    expect(h, "no else branch — the slot can render nothing").toMatch(/\)\s*:\s*\(/);
  });

  it("explains why MWR is missing rather than going blank", () => {
    expect(headline()).toMatch(/transaction history/i);
  });

  it("explains a missing TWR too", () => {
    expect(headline()).toMatch(/price history/i);
  });

  it("leads with investor language instead of unexplained return acronyms", () => {
    expect(SRC).toContain(">Market return</button>");
    expect(SRC).toContain(">My return</button>");
    expect(SRC).not.toContain(">TWR</button>");
    expect(SRC).not.toContain(">MWR</button>");
  });

  it("does not gate the whole slot on one mode's value being present", () => {
    const h = headline();
    expect(h).not.toMatch(/returnMode === "mwr" && mwr != null &&/);
    expect(h).not.toMatch(/returnMode === "twr" && twr != null &&/);
  });

  it("keeps the header two-sided so the controls cannot drift back left-empty", () => {
    // `.perfChartHeader` is declared more than once — the base rule plus a
    // narrow-viewport override that only sets flex-wrap. Check every block
    // rather than the first one found, which is the media query.
    const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");
    const blocks = [...css.matchAll(/\.perfChartHeader\s*\{([^}]*)\}/g)].map((m) => m[1]);
    expect(blocks.length).toBeGreaterThan(0);
    expect(
      blocks.some((b) => /justify-content:\s*space-between/.test(b)),
      "no .perfChartHeader rule sets space-between",
    ).toBe(true);
    expect(
      blocks.some((b) => /justify-content:\s*flex-end/.test(b)),
      "a .perfChartHeader rule still right-aligns, which empties the left half",
    ).toBe(false);
  });

  it("has no full-width return bars left below the header", () => {
    // The old layout put the return in its own strip under the controls.
    expect(SRC).not.toMatch(/background: "var\(--card2, rgba\(51,136,204,0\.06\)\)"/);
  });

  it("shares period changes with chart-adjacent explanations", () => {
    expect(SRC).toContain("onWindowChange?: (window: WindowKey) => void");
    expect(SRC).toContain("onWindowChange?.(w.key)");
  });
});
