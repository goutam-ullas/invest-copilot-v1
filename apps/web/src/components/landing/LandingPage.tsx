import { FaqAccordion, HashScroller } from "./LandingInteractive";
import { LandingNav } from "./LandingNav";
import { TrackedLandingLink } from "./TrackedLandingLink";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import { BuildBar, CompareBars } from "@/components/charts/Bars";
import { PRODUCT_CONTRACT } from "@/lib/productContract";
import { PUBLIC_FOOTER_LINKS } from "@/lib/publicNav";

const PRICING_V2 = process.env.NEXT_PUBLIC_PRICING_V2 !== "0";

const HERO_HEADLINE = PRODUCT_CONTRACT.headline;
const HERO_PROMISE = PRODUCT_CONTRACT.audience;
const HERO_SUBCOPY = PRODUCT_CONTRACT.promise;

const SAMPLE_EXPOSURE_PARTS = [
  { label: "Direct NVDA", value: "28.1%", pct: 28.1, swatch: "var(--accent)" },
  { label: "Through funds", value: "+3.1%", pct: 3.1, swatch: "var(--tone-warn)" },
];

const SAMPLE_TAX_TIMING = [
  { label: "Trim today", value: "$4,210", amt: 4210, tone: "var(--tone-warn)" },
  { label: "In 47 days", value: "$3,180", amt: 3180, tone: "var(--accent)" },
];

const INPUT_LADDER_STEPS = [
  ["Rough position", "Ticker, approximate value, and any employer grants. Enough to see whether the position deserves a closer look."],
  ["Holdings upload", "A CSV, screenshot, or statement adds account and fund context without connecting a broker."],
  ["Tax lots and grants", "Dates, prices, and vesting detail turn the estimate into a lot-level cost map."],
  ["Read-only broker", "Keeps positions current after the value is clear. Dawo cannot trade or move money."],
];

const FAQS = [
  {
    q: "Can I import my existing portfolio?",
    a: "Yes. Connect through SnapTrade, upload a CSV or screenshot, or enter positions manually. Dawo combines the accounts you choose into one portfolio view.",
  },
  {
    q: "What does Dawo cost?",
    a: "Nothing during beta. Research, portfolio work, planning, and tax-cost maps are free with no credit card or trial clock. A paid plan will come later, but the final structure has not been set.",
  },
  {
    q: "Why do I need an account?",
    a: "You do not need one to explore the sample or run the quick check. An account saves your portfolio, views, targets, and revisit triggers. Your email is used when something you chose to watch changes.",
  },
  {
    q: "How is this different from a generic ticker page?",
    a: "A ticker page stops at the company. Dawo connects company evidence to the position you actually own, the target you choose, the tax cost of changing it, and the condition that should bring the decision back later.",
  },
  {
    q: "Will Dawo tell me what to buy or sell?",
    a: "No. Dawo computes, sources, and compares. It shows what the current price assumes, where the evidence leans, and what different paths would cost. You decide what belongs in your portfolio.",
  },
];

function HeroDecisionPreview() {
  return (
    <div className="landingDecisionPreview" aria-label="Illustrative Dawo analysis of an NVDA portfolio decision">
      <div className="landingDecisionPreviewTop">
        <div>
          <span className="landingProofLabel">Dawo found</span>
          <h2>NVDA is larger than it looks. Waiting 47 days could save about $1k.</h2>
        </div>
        <span className="landingDecisionBadge">Demo portfolio</span>
      </div>

      <div className="landingDecisionPreviewRow landingDecisionExposure">
        <div className="landingDecisionPreviewRowHead">
          <div>
            <span>Hidden exposure</span>
            <strong>3.1% more NVDA through funds</strong>
          </div>
          <b className="rd-num">31.2%</b>
        </div>
        <BuildBar
          parts={SAMPLE_EXPOSURE_PARTS}
          total="31.2%"
          label="NVDA is 28.1% directly held and 3.1% through funds, for 31.2% all in"
        />
      </div>

      <div className="landingDecisionPreviewGrid">
        <div className="landingDecisionPreviewFact">
          <span>What the thesis needs</span>
          <strong>Price needs +46% data-center growth</strong>
          <small>Last print +117% · trend +40%</small>
        </div>
        <div className="landingDecisionPreviewFact">
          <span>What timing changes</span>
          <strong>About $1k less in 47 days</strong>
          <small>$4.2k today · $3.2k then · estimated</small>
        </div>
      </div>

      <div className="landingDecisionWatch">
        <span className="landingDecisionWatchDot" aria-hidden />
        <div>
          <span>What could change the view</span>
          <strong>Next data-center revenue print</strong>
        </div>
        <small>Revisit only when the reported driver changes.</small>
      </div>

      <p className="landingDecisionPreviewNote">Illustrative figures. Dawo supplies the record; you choose the path.</p>
    </div>
  );
}

function ProductWorkflow() {
  const steps = [
    ["Scan the whole portfolio", "See concentration, correlated bets, performance, health, and the questions worth opening first."],
    ["Open the holding or idea that matters", "Compare what the price needs with the latest print, the trend, and the sourced evidence."],
    ["Compare paths and costs", "Change the target and compare hold, trim now, or wait for a tax date without executing anything."],
    ["Keep the next check attached", "Save the reported driver, date, or policy band that should bring the decision back."],
  ];

  return (
    <div className="landingWorkflowFocus">
      <div className="landingWorkflowVisual">
        <picture>
          <source media="(max-width: 700px)" srcSet="/dawo-landing-hero-mobile.png" />
          <img
            src="/dawo-landing-hero.png"
            alt="Dawo sample workspace connecting portfolio exposure, price-implied research, and a tax-cost map."
            width="2200"
            height="1447"
          />
        </picture>
        <p>One illustrative sample portfolio carried from exposure to a decision record.</p>
      </div>
      <ol className="landingWorkflowSteps">
        {steps.map(([title, body], index) => (
          <li key={title}>
            <span>{index + 1}</span>
            <div>
              <strong>{title}</strong>
              <p>{body}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function LandingPage() {
  return (
    <div className="landing landingFocused">
      <HashScroller />
      <LandingNav current="home" />

      <main>
        <section className="landingSection landingHero">
          <div className="landingHeroGrid landingHeroGridFocused">
            <div className="landingHeroCopy">
              <h1 className="landingH1 landingH1Lean">
                <span className="landingHeroHeadlinePrimary">{HERO_HEADLINE}</span>
              </h1>
              <p className="landingHeroLead">{HERO_PROMISE}</p>
              <p className="landingSub">{HERO_SUBCOPY}</p>
              <div className="landingHeroProofs" aria-label="What Dawo helps you do">
                <span>Find the holdings and ideas that need a closer look</span>
                <span>Compare hold, trim, and wait after tax</span>
                <span>Revisit only when the evidence changes</span>
              </div>
              <div className="landingCtas">
                <TrackedLandingLink href="/demo" className="landingCtaPrimary" event={{ source: "hero", intent: "explore_sample_portfolio" }}>
                  Explore a sample portfolio
                </TrackedLandingLink>
                <TrackedLandingLink href="/signup" className="landingHeroSecondary" event={{ source: "hero", intent: "start_with_portfolio" }}>
                  Start with my portfolio →
                </TrackedLandingLink>
              </div>
              <p className="landingHeroFineprint">
                {PRICING_V2
                  ? "Free during beta · Read-only broker access · Research, not advice"
                  : "Read-only broker access · Research, not advice"}
              </p>
            </div>
            <HeroDecisionPreview />
          </div>

          <ul className="landingTrustStrip" aria-label="How Dawo handles data and analysis">
            {[
              ["Inputs are sourced; outputs are labeled.", "Reported facts stay separate from Dawo calculations."],
              ["Read-only by design.", "Dawo can see positions but cannot trade or move money."],
              ["Never used to train AI.", "No ads, no data sales, and your portfolio produces only your analysis."],
            ].map(([lead, rest]) => (
              <li key={lead}>
                <svg aria-hidden width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="landingTrustMark"><path d="M20 6 9 17l-5-5" /></svg>
                <span><strong>{lead}</strong> {rest}</span>
              </li>
            ))}
          </ul>
        </section>

        <section id="portfolio" className="landingSection landingWorkflowSection">
          <h2 className="landingSectionTitle">From portfolio signal to decision record.</h2>
          <p className="landingSectionSub">
            Dawo starts with the whole portfolio, then goes deep only where a holding, an idea, or a target deserves a decision.
          </p>
          <div className="landingScopeStrip" aria-label="Dawo product scope">
            <div>
              <span>Portfolio</span>
              <strong>See what deserves attention</strong>
              <p>Exposure, performance, health, correlations, themes, and open questions.</p>
            </div>
            <div>
              <span>Research</span>
              <strong>Test what the price assumes</strong>
              <p>Reported drivers, sourced evidence, scenarios, and the view you choose to record.</p>
            </div>
            <div>
              <span>Decisions</span>
              <strong>Compare paths and keep watch</strong>
              <p>Targets, tax costs, timing, decision triggers, and the daily brief.</p>
            </div>
          </div>
          <ProductWorkflow />
        </section>

        <section id="quick-check" className="landingSection landingQuickCheckSection">
          <div className="landingSectionSplit landingQuickCheckIntro">
            <div>
              <h2 className="landingSectionTitle">Try Dawo on one position.</h2>
              <p className="landingSectionSub landingSectionSubLeft">
                This is the lightest way to see the exposure and cost logic before adding a full portfolio.
              </p>
            </div>
            <div className="landingQualification">
              <div className="landingProofLabel">A useful starting point for</div>
              <p>Employer stock, RSUs, ESPP, options, taxable holdings, or any position where changing course could be expensive.</p>
            </div>
          </div>
          <ManualConcentrationCheck />
        </section>

        <section id="plan" className="landingSection landingPathsSection">
          <h2 className="landingSectionTitle">Compare the paths before you choose one.</h2>
          <p className="landingSectionSub">
            Dawo changes the arithmetic as you change the target, timing, or assumptions. Nothing is sold and no path is chosen for you.
          </p>
          <div className="landingPathChoices" aria-label="Illustrative paths for a large position">
            <div><span>Hold</span><strong>31.2% remains</strong><small>Keep the thesis and next print attached.</small></div>
            <div><span>Trim today</span><strong>Move toward 20%</strong><small>See the lots, gain, and estimated tax now.</small></div>
            <div><span>Wait 47 days</span><strong>About $1k less cost</strong><small>Keep the exposure longer to cross a lot date.</small></div>
          </div>
          <div className="landingOutcomeGrid">
            <div className="landingOutcomePanel">
              <div className="landingProofLabel">Estimated cost by timing</div>
              <h3>A tax date changes the comparison.</h3>
              <CompareBars rows={SAMPLE_TAX_TIMING} label="Estimated all-in cost is $4,210 trimming today and $3,180 in 47 days" />
              <p>Figures come from the lots and rates supplied for the sample. Tax-cost maps are estimates, not tax advice.</p>
            </div>
            <div className="landingOutcomePanel landingOutcomeWatch">
              <div className="landingProofLabel">Daily brief</div>
              <h3>One thesis needs a look.</h3>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotWarn" />
                <div><b>NVDA data-center print</b><p>Still above the price-needed bar; the gross-margin watch is unchanged.</p></div>
              </div>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotQuiet" />
                <div><b>No action on the rest</b><p>Dawo checked the portfolio and kept the list short.</p></div>
              </div>
            </div>
          </div>
        </section>

        <section id="ledger-proof" className="landingSection landingLedgerProof">
          <div className="landingLedgerCopy">
            <div className="landingProofLabel">Public Ledger</div>
            <h2>A read should be testable later.</h2>
            <p>Dawo records what the price needed, what the company reported next, and how the stock moved after the print. The result stays visible whether the original read held up or not.</p>
            <a href="/ledger" className="landingHeroSecondary">Review resolved reads →</a>
          </div>
          <div className="landingLedgerSequence" aria-label="How a Dawo read is checked">
            <div><span>1</span><small>At analysis</small><strong>What the price needed</strong></div>
            <div><span>2</span><small>Next print</small><strong>What the driver delivered</strong></div>
            <div><span>3</span><small>Market response</small><strong>How the stock moved</strong></div>
          </div>
        </section>

        <section id="trust-ladder" className="landingSection landingInputSection">
          <h2 className="landingSectionTitle">Start with as little data as you want.</h2>
          <p className="landingSectionSub">
            Add precision only when it improves the answer. Broker access is optional and never the front door.
          </p>
          <div className="landingInputLadder">
            {INPUT_LADDER_STEPS.map(([title, body], index) => (
              <div key={title} className="landingInputStep">
                <span className="rd-num">{index + 1}</span>
                <div><strong>{title}</strong><p>{body}</p></div>
              </div>
            ))}
          </div>
          <div className="landingTrustLinks">
            <a href="/trust">See how data and access work →</a>
            <a href="/methodology">See how a read is made →</a>
          </div>
        </section>

        <section id="faq" className="landingSection landingFaqSection">
          <h2 className="landingSectionTitle">Frequently asked questions</h2>
          <FaqAccordion faqs={FAQS} />
          <script
            type="application/ld+json"
            dangerouslySetInnerHTML={{
              __html: JSON.stringify({
                "@context": "https://schema.org",
                "@type": "FAQPage",
                mainEntity: FAQS.map((faq) => ({
                  "@type": "Question",
                  name: faq.q,
                  acceptedAnswer: { "@type": "Answer", text: faq.a },
                })),
              }),
            }}
          />
        </section>

        <section className="landingSection landingClosingCta">
          <h2>See one portfolio decision from start to watch.</h2>
          <p>Open the sample, change the target, inspect the cost map, and see what Dawo keeps attached.</p>
          <div className="landingCtas">
            <TrackedLandingLink href="/demo" className="landingCtaPrimary" event={{ source: "final_cta", intent: "explore_sample_portfolio" }}>
              Explore a sample portfolio
            </TrackedLandingLink>
            <TrackedLandingLink href="/signup" className="landingHeroSecondary" event={{ source: "final_cta", intent: "start_with_portfolio" }}>
              Start with my portfolio →
            </TrackedLandingLink>
          </div>
        </section>
      </main>

      <footer className="landingFooter">
        <div className="landingFooterLinks">
          {PUBLIC_FOOTER_LINKS.map((link) => <a key={link.href} href={link.href}>{link.label}</a>)}
        </div>
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
        <div className="landingFooterBeta">
          <span className="landingFooterBetaTag">BETA</span>
          <span>{PRICING_V2 ? "Free during beta · Read-only broker access · Research, not advice" : "Read-only broker access · Research, not advice"}</span>
          <a href="/contact" className="landingFooterBetaLink">Send feedback →</a>
        </div>
        <p className="landingDisclaimer">
          Dawo provides data-driven investment research for informational and educational purposes only.
          Nothing on this site is investment, financial, tax, or professional advice. Investing involves risk,
          including possible loss of principal.
        </p>
      </footer>
    </div>
  );
}
