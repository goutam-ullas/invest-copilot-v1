/**
 * The landing page must describe the model the API serves, and must stay lean.
 *
 * Two failures this guards, both of which happened:
 *   1. The frontend flag defaulted OFF while the backend's `BETA_ALL_FREE`
 *      defaulted ON, so the API served "everything free" while the page
 *      advertised "then Pro $19/mo".
 *   2. Three CTAs pointed at the demo and only two were converted; the third
 *      sat further down the page and shipped unnoticed.
 *
 * And one it prevents: the page regrowing into a product tour. It carried
 * twenty "illustrative example" disclaimers, a hero screenshot and three mock
 * walkthroughs — all of it describing the product to people who had arrived
 * to use it.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SRC = readFileSync(
  join(__dirname, "..", "components", "landing", "LandingPage.tsx"),
  "utf8",
);

const DEMO_SRC = readFileSync(
  join(__dirname, "..", "app", "demo", "page.tsx"),
  "utf8",
);

const CONTRACT_SRC = readFileSync(
  join(__dirname, "..", "lib", "productContract.ts"),
  "utf8",
);

const GLOBAL_CSS = readFileSync(
  join(__dirname, "..", "app", "globals.css"),
  "utf8",
);

/** The nav and mobile menu live here; they link into LandingPage's sections. */
const INTERACTIVE = readFileSync(
  join(__dirname, "..", "components", "landing", "LandingInteractive.tsx"),
  "utf8",
);

const PUBLIC_NAV = readFileSync(
  join(__dirname, "..", "lib", "publicNav.ts"),
  "utf8",
);

const LEGAL_NAV = readFileSync(
  join(__dirname, "..", "components", "legal", "LegalNav.tsx"),
  "utf8",
);

const PUBLIC_FOOTER = readFileSync(
  join(__dirname, "..", "components", "landing", "PublicFooter.tsx"),
  "utf8",
);

const LANDING_NAV = readFileSync(
  join(__dirname, "..", "components", "landing", "LandingNav.tsx"),
  "utf8",
);

const INTERNAL_ACCURACY = readFileSync(
  join(__dirname, "..", "app", "accuracy", "internal", "page.tsx"),
  "utf8",
);

/** What actually reaches a visitor: comments removed (a comment documenting
 *  the old pricing must not fail the guard against advertising it), and the
 *  `: (...)` / `: "..."` fallback arms removed too — those render only with
 *  the flag off and may describe the old model. */
function betaBranchOnly(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/PRICING_V2\s*\?\s*"([^"]*)"\s*:\s*"[^"]*"/g, '"$1"')
    .replace(/\)\s*:\s*\(([\s\S]*?)\)\}/g, ")}");
}

describe("the landing page matches the model the API serves", () => {
  it("defaults to the beta model rather than opting into it", () => {
    expect(SRC).toContain('process.env.NEXT_PUBLIC_PRICING_V2 !== "0"');
    expect(SRC).not.toContain('process.env.NEXT_PUBLIC_PRICING_V2 === "1"');
  });

  it("quotes no subscription price, because nothing is priced during beta", () => {
    // Anchored to a *rate* — a bare "$19" also matched illustrative stock
    // prices back when the page had any.
    expect(betaBranchOnly(SRC)).not.toMatch(/\$\s?\d+\s?\/\s?mo/i);
    expect(betaBranchOnly(SRC)).not.toMatch(/per month/i);
  });

  it("answers why an account is needed without claiming unavailable external alerts", () => {
    expect(SRC).toContain("Why do I need an account?");
    expect(SRC).toContain("external alerts are not yet part of the beta");
  });

  it("keeps valuation language diagnostic rather than presenting forecasts or requirements", () => {
    expect(SRC).toContain("Verify hidden exposure and what today&apos;s price assumes");
    expect(SRC).toContain("saved growth stress");
    expect(SRC).not.toContain("AVGO needs");
    expect(SRC).not.toContain("growth requirement");
    expect(SRC).not.toContain("what the price needed");
  });
});

describe("the public site has one nav", () => {
  // Six pages each carried their own copy of the nav. Two had drifted onto a
  // dead `/#how` link, contact had a third variant with its own dead
  // `/#sample`, and none of them offered the same set of destinations.
  const PAGES = [
    "app/methodology/page.tsx",
    "app/blog/page.tsx",
    "app/blog/hims-hers-regulatory-bet/page.tsx",
    "app/blog/nvidia-valuation-decomposition/page.tsx",
    "app/accuracy/page.tsx",
  ];

  it.each(PAGES)("%s uses the shared nav rather than its own copy", (rel) => {
    const src = readFileSync(join(__dirname, "..", rel), "utf8");
    expect(src).toContain("<LandingNav");
    expect(src).not.toContain('<nav className="landingNav">');
  });

  it.each(PAGES)("%s links to no section that was removed", (rel) => {
    const src = readFileSync(join(__dirname, "..", rel), "utf8");
    expect(src).not.toMatch(/href="\/#(how|depth|sample)"/);
  });

  it("drives desktop nav, mobile menu, legal nav and public footer from shared public navigation", () => {
    expect(PUBLIC_NAV).toContain('href: "/ledger"');
    expect(PUBLIC_NAV).toContain('href: "/trust"');
    expect(PUBLIC_NAV).toContain('label: "Data & access"');
    expect(PUBLIC_NAV).not.toContain('label: "Trust"');
    expect(SRC).toContain("PUBLIC_FOOTER_LINKS.map");
    expect(INTERACTIVE).toContain("PUBLIC_NAV_LINKS.map");
    expect(INTERACTIVE).toContain("PUBLIC_SECONDARY_LINKS[0]");
    expect(INTERACTIVE).not.toContain('href="#faq"');
    expect(LEGAL_NAV).toContain("PUBLIC_NAV_LINKS.map");
    expect(LEGAL_NAV).not.toContain('/#sample');
    expect(PUBLIC_FOOTER).toContain("PUBLIC_FOOTER_LINKS.map");
    expect(INTERNAL_ACCURACY).toContain("PUBLIC_NAV_LINKS.map");
    expect(INTERNAL_ACCURACY).not.toMatch(/href="\/#(how|sample|faq)"/);
    expect(INTERNAL_ACCURACY).not.toContain("Get started free");
  });

  it("keeps contact off the site nav, like signing in", () => {
    // Getting in touch is an errand, not a destination.
    const src = readFileSync(join(__dirname, "..", "app/contact/page.tsx"), "utf8");
    expect(src).toContain("authPageCentered");
    expect(src).not.toContain("legalNav");
  });
});

describe("the landing page stays lean", () => {
  it("uses dark fills and neutral links for landing actions", () => {
    expect(GLOBAL_CSS).toContain(".landingFocused .landingNavCta");
    expect(GLOBAL_CSS).toContain(".landingFocused .manualCheckPrimary");
    expect(GLOBAL_CSS).toContain("body:has(.landingFocused) .consentBannerBtnPrimary");
    expect(GLOBAL_CSS).toContain("background: var(--text) !important");
    expect(GLOBAL_CSS).toMatch(/\.landingHeroSecondary \{[^}]*color: var\(--text\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingInlineAction \{[^}]*color: var\(--text\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingTrustLinks a \{[^}]*color: var\(--text-2\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingFooterBetaLink \{[^}]*color: var\(--text-2\)/);
    expect(INTERACTIVE).not.toContain('style={{ color: "var(--accent-text)" }}');
  });

  it("keeps beta labels neutral and blue for product meaning", () => {
    expect(LANDING_NAV).toContain('className="landingBetaTag"');
    expect(LANDING_NAV).not.toContain('color: "var(--accent-text');
    expect(GLOBAL_CSS).toMatch(/\.landingBetaTag \{[^}]*color: var\(--muted\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingFooterBetaTag \{[^}]*color: var\(--muted\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingDecisionBadge \{[^}]*color: var\(--accent-text\)/);
    expect(GLOBAL_CSS).toMatch(/\.landingDecisionPreviewRowHead b \{[^}]*color: var\(--accent-text\)/);
  });

  it("contains the island offset inside the landing canvas", () => {
    expect(GLOBAL_CSS).toContain("padding-top: 12px");
    expect(GLOBAL_CSS).toContain(".landingFocused .landingNav");
    expect(GLOBAL_CSS).toContain("margin-top: 0");
  });

  it("labels every block of illustrative data as illustrative", () => {
    // The demo sections show the product, which is their job. What must not
    // happen is fabricated numbers presented as live ones — the disclaimer
    // count should track the mock blocks, not drift below them.
    const mocks = (SRC.match(/DEMO_[A-Z_]+\.map|<DemoCycler/g) ?? []).length;
    const disclaimers = (SRC.match(/[Ii]llustrative/g) ?? []).length;
    expect(disclaimers).toBeGreaterThanOrEqual(Math.min(mocks, 3));
  });

  it("keeps decoration out of the hero", () => {
    // The screenshot was above the fold and showed nothing a visitor could
    // act on. The demo sections below earn their space by being specific.
    const renderedSrc = betaBranchOnly(SRC);
    expect(renderedSrc).not.toContain("dawo-hero.png");
    expect(renderedSrc).not.toContain('className="landingHeroArtifact"');
    expect(renderedSrc).not.toContain("/dawo-landing-hero.png");
    expect(renderedSrc).not.toContain("/dawo-landing-hero-mobile.png");
    expect(renderedSrc).toContain('className="landingDecisionQueue"');
    expect(renderedSrc).toContain("SAMPLE_DECISION_QUEUE.map");
  });

  it("offers one way in, not a chooser", () => {
    // The three arrivals are a lens for building the product, not three cards
    // for a visitor to pick between.
    expect(SRC).not.toContain("landingDoors");
    expect(SRC).not.toContain("landingDoorGrid");
    expect(SRC).not.toContain("DECISION_DOORS");
    // One in the hero, one closing the page, one to the methodology. More
    // than that and the page is asking a visitor to choose again.
    const primaries = betaBranchOnly(SRC).match(/className="landingCtaPrimary"/g) ?? [];
    expect(primaries.length).toBeLessThanOrEqual(2);
  });

  it("has no anchor pointing at a section that was removed", () => {
    // `#how` and `#depth` outlived the sections they pointed at — the same
    // class as the `#markets` route that outlived its screen. Both files are
    // scanned: the sections are declared in one and linked from two, and the
    // first version of this test read only the first, so a dead `#how` sat in
    // the mobile menu unnoticed.
    const ids = new Set([...SRC.matchAll(/id="([a-z-]+)"/g)].map((m) => m[1]));
    for (const src of [SRC, INTERACTIVE]) {
      const anchors = [...src.matchAll(/href="#([a-z-]+)"/g)].map((m) => m[1]);
      for (const a of anchors) expect(ids.has(a), `dead anchor #${a}`).toBe(true);
    }
  });

  it("keeps the hero headline unpilled and oriented around the advised review workflow", () => {
    expect(SRC).toContain("HERO_HEADLINE");
    expect(SRC).toContain("PRODUCT_CONTRACT.headline");
    expect(SRC).toContain("PRODUCT_CONTRACT.audience");
    expect(SRC).toContain("PRODUCT_CONTRACT.promise");
    expect(CONTRACT_SRC).toContain("Understand your portfolio before the next wealth review.");
    expect(CONTRACT_SRC).toContain("Know what deserves a conversation, verify the evidence, and keep what was agreed attached to the portfolio.");
    expect(CONTRACT_SRC).toContain("Dawo turns your accounts, portfolio priorities, adviser proposals, questions, and follow-ups into one client-owned review workspace.");
    expect(SRC).toContain("Inputs are sourced; outputs are labeled.");
    expect(SRC).toContain("See the whole portfolio and the priorities worth discussing");
    expect(SRC).toContain("Verify hidden exposure and what today&apos;s price assumes");
    expect(SRC).toContain("Walk into each review with questions, evidence, and a durable record");
    expect(SRC).toContain("Growth exposure is <b className=\"rd-num\">42.3%</b>");
    expect(SRC).toContain("Explore a sample portfolio");
    expect(SRC).toContain("Start with my portfolio");
    expect(SRC).toContain('href="/demo"');
    expect(SRC).not.toContain("Run a sample concentration check");
    expect(SRC).not.toContain("Run the sample check");
    expect(SRC).not.toContain('/demo#tax-cost-map');
    expect(SRC).not.toContain("Finds hidden concentration");
    expect(SRC).not.toContain("Maps lot-level tax cost");
    expect(SRC).not.toContain("Watches the decision trigger");
    expect(SRC).toContain("Start with the portfolio, then prepare the conversation.");
    expect(SRC).not.toContain("landingScopeStrip");
    expect(SRC).not.toContain("landingWorkflowSteps");
    expect(SRC).toContain("Illustrative ledger row");
    expect(SRC).toContain("Inspect the public ledger");
    expect(SRC).not.toContain("Review resolved reads");
    expect(SRC).toContain("November review · $100K across 9 holdings.");
    expect(SRC).toContain("Accounts, hidden exposures, and adviser context stay together");
    expect(SRC).toContain("3 inputs unresolved");
    expect(SRC).toContain("Verify the growth exposure");
    expect(SRC).toContain("Prepare");
    expect(SRC).toContain("Examine");
    expect(SRC).toContain("Discuss");
    expect(SRC).toContain("Record &amp; follow-up");
    expect(SRC).toContain("A read should be testable later.");
    expect(SRC).toContain("Start with as little data as you want.");
    expect(SRC).toContain("ManualConcentrationCheck");
    expect(betaBranchOnly(SRC)).not.toContain("Every number is a print.");
    expect(SRC).toContain("landingHeroHeadlinePrimary");
    expect(SRC).toContain("landingHeroLead");
    expect(SRC).toContain("landingDecisionStages");
    expect(SRC).not.toContain("landingHeroEyebrow");
    const headline = CONTRACT_SRC.match(/headline:\s*"([^"]+)"/)?.[1] ?? "";
    expect(headline.length).toBeLessThan(90);
    expect(headline.endsWith(".")).toBe(true);
  });

  it("starts the live demo from portfolio truth unless the visitor typed driver values first", () => {
    expect(DEMO_SRC).toContain('let route = "/#portfolio"');
    expect(DEMO_SRC).toContain('sessionStorage.setItem("dawo_demo_landed_on_portfolio", "1")');
    expect(DEMO_SRC).toContain('sessionStorage.getItem("dawo_demo_you")');
    expect(DEMO_SRC).toContain('route = `/#symbol/${DEMO_LANDING_SYMBOL}`');
  });
});
