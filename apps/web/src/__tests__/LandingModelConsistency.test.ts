/**
 * The landing page must describe the model the API is actually serving.
 *
 * This has drifted twice in one day:
 *   1. The frontend flag defaulted OFF while the backend's `BETA_ALL_FREE`
 *      defaulted ON, so the API served "everything free, account is the only
 *      line" while the page advertised "then Pro $19/mo".
 *   2. Three CTAs pointed at the demo and only two were converted; the third
 *      sat further down the page and shipped unnoticed.
 *
 * Both were invisible — the page rendered, typechecked and deployed fine. So
 * this reads the source and asserts the two halves agree.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SRC = readFileSync(
  join(__dirname, "..", "components", "landing", "LandingPage.tsx"),
  "utf8",
);

/** What actually reaches a visitor: comments removed (a comment documenting
 *  the old pricing must not fail the guard against advertising it), and the
 *  `: (...)` / `: "..."` fallback arms removed too — those render only with
 *  the flag off and are allowed to describe the old model. */
function betaBranchOnly(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/PRICING_V2\s*\?\s*"([^"]*)"\s*:\s*"[^"]*"/g, '"$1"')
    .replace(/\)\s*:\s*\(([\s\S]*?)\)\}/g, ")}");
}

describe("the landing page matches the model the API serves", () => {
  it("defaults to the beta model rather than opting into it", () => {
    // `=== "1"` would mean the page stays on the old copy until someone
    // remembers to set a Vercel var — which is exactly how it drifted.
    expect(SRC).toContain('process.env.NEXT_PUBLIC_PRICING_V2 !== "0"');
    expect(SRC).not.toContain('process.env.NEXT_PUBLIC_PRICING_V2 === "1"');
  });

  it("quotes no subscription price, because nothing is priced during beta", () => {
    // Anchored to a *rate* — a bare "$19" also matches the illustrative stock
    // prices in the demo data, which are not a pricing claim.
    expect(betaBranchOnly(SRC)).not.toMatch(/\$\s?\d+\s?\/\s?mo/i);
    expect(betaBranchOnly(SRC)).not.toMatch(/per month/i);
  });

  it("never sends a primary call to action to the demo", () => {
    // The demo is fine as a *secondary* link — it is still the best way to see
    // the portfolio surfaces. What must not happen is the top-of-funnel button
    // pointing at it while the lab, which needs no account, stays hidden.
    // (Other primaries, e.g. the methodology link, are legitimately neither.)
    const beta = betaBranchOnly(SRC);
    const primaries = beta.match(/href="([^"]+)"\s+className="landingCtaPrimary"/g) ?? [];
    expect(primaries.length).toBeGreaterThan(0);
    for (const cta of primaries) {
      expect(cta).not.toContain('href="/demo"');
    }
    expect(beta).toContain('href="/lab" className="landingCtaPrimary"');
  });

  it("answers why an account is needed, and names the email reason", () => {
    expect(SRC).toContain("Why do I need an account?");
    expect(SRC).toMatch(/email/i);
  });

  // --- the journey design ------------------------------------------------
  //
  // Three arrivals, three doors, one loop. The failure this guards is the
  // page drifting back to a single door — which is how it ended up selling
  // stock research while its button opened an allocation lab.

  it("offers a door for each of the three arrivals", () => {
    for (const href of ["/diagnose", "/lab", "/demo"]) {
      expect(SRC).toContain(`href: "${href}"`);
    }
  });

  it("leads with the portfolio door, not the lab", () => {
    // Largest segment, and the only one that answers a stranger in twenty
    // seconds with nothing connected.
    const doors = SRC.slice(SRC.indexOf("const DOORS"));
    expect(doors.indexOf('href: "/diagnose"')).toBeLessThan(doors.indexOf('href: "/lab"'));
  });

  it("describes the loop, not just the pipeline", () => {
    // The old three steps stopped at "you get a verdict", which is where the
    // value begins. Asserted on structure rather than phrasing — four steps
    // reaching a record — so the copy can be rewritten without fighting this.
    const beta = betaBranchOnly(SRC);
    const steps = beta.match(/title: "([^"]+)", desc:/g) ?? [];
    expect(steps.length).toBeGreaterThanOrEqual(4);
    expect(beta).toMatch(/record/i);
    expect(beta).toMatch(/trigger|change/i);
  });
});
