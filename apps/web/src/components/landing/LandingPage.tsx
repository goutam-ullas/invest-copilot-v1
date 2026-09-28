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

const SAMPLE_CLUSTER_PARTS = [
  { label: "TSM", value: "17.9%", pct: 17.9, swatch: "var(--accent)" },
  { label: "MSFT", value: "15.4%", pct: 15.4, swatch: "var(--tone-info)" },
  { label: "NVDA", value: "5.6%", pct: 5.6, swatch: "var(--tone-warn)" },
  { label: "AVGO", value: "3.5%", pct: 3.5, swatch: "var(--tone-good)" },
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
    a: "Nothing during beta. Portfolio analysis, research, decision work, and tax-cost maps are free with no credit card or trial clock. A paid plan will come later, but the final structure has not been set.",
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
    <div className="landingDecisionPreview" aria-label="Illustrative Dawo decision brief for a High Growth portfolio exposure">
      <div className="landingDecisionStages" aria-label="Decision workflow">
        <span className="is-active">Understand</span>
        <span>Decide</span>
        <span>Compare</span>
        <span>Record &amp; watch</span>
      </div>
      <div className="landingDecisionPreviewTop">
        <div>
          <span className="landingProofLabel">Live decision brief</span>
          <h2>High Growth · 42% across TSM, MSFT, NVDA, AVGO.</h2>
        </div>
        <span className="landingDecisionBadge">Needs a target</span>
      </div>

      <div className="landingDecisionPreviewRow landingDecisionExposure">
        <div className="landingDecisionPreviewRowHead">
          <div>
            <span>Combined exposure</span>
            <strong>$43K is tied to one related portfolio bet</strong>
          </div>
          <b className="rd-num">42.3%</b>
        </div>
        <BuildBar
          parts={SAMPLE_CLUSTER_PARTS}
          total="42.3%"
          label="TSM, MSFT, NVDA, and AVGO make up 42.3% of the sample portfolio"
        />
      </div>

      <div className="landingDecisionPreviewGrid">
        <div className="landingDecisionPreviewFact">
          <span>Evidence path</span>
          <strong>4 held names to inspect</strong>
          <small>Use the reads to decide what still deserves capital.</small>
        </div>
        <div className="landingDecisionPreviewFact">
          <span>Tax and trading cost</span>
          <strong>Priced after target</strong>
          <small>Choose the target mix first; route comparison follows.</small>
        </div>
      </div>

      <div className="landingDecisionNext">
        <div>
          <span>Next</span>
          <strong>Choose the target mix</strong>
          <small>Tax and execution routes come next.</small>
        </div>
        <a href="/demo">Shape target mix <span aria-hidden>→</span></a>
      </div>

      <p className="landingDecisionPreviewNote">Illustrative sample portfolio. Dawo supplies the record; you choose the path.</p>
    </div>
  );
}

function ProductWorkflow() {
  const steps = [
    ["Portfolio ranks the decisions", "See the single names, related exposures, and whole-portfolio choices most likely to change the outcome."],
    ["Understand the real question", "Review the capital affected, evidence path, and whether the decision belongs to one name or a cluster."],
    ["Choose before Dawo prices", "Set the intended weight or target mix first; then compare the tax and execution routes that can reach it."],
    ["Record the call and watch", "Keep the reason, evidence, and next reported trigger attached so the decision returns only when it should."],
  ];

  return (
    <div className="landingWorkflowFocus">
      <div className="landingWorkflowVisual">
        <picture>
          <source media="(max-width: 700px)" srcSet="/dawo-landing-hero-mobile.png" />
          <img
            src="/dawo-landing-hero.png"
            alt="Dawo sample Portfolio ranking the decisions most likely to change the portfolio."
            width="1440"
            height="900"
          />
        </picture>
        <p>The current sample workspace, with decision-changing findings ranked before any target is chosen.</p>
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
                <span>Rank the portfolio decisions that matter</span>
                <span>Understand the evidence, then choose the target</span>
                <span>Compare the route and keep the next trigger attached</span>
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
        </section>

        <section className="landingTrustBand" aria-label="How Dawo handles data and analysis">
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
            Dawo starts with the whole portfolio, ranks what can change a decision, and carries the selected question through one explicit workflow.
          </p>
          <div className="landingScopeStrip" aria-label="Dawo product scope">
            <div>
              <span>Portfolio</span>
              <strong>Rank what can change a decision</strong>
              <p>Single names, related exposures, whole-portfolio choices, and the capital each one affects.</p>
            </div>
            <div>
              <span>Decisions</span>
              <strong>Understand, choose, compare</strong>
              <p>Move from the decision brief to a target, then price tax and execution routes.</p>
            </div>
            <div>
              <span>Research</span>
              <strong>Test what the price assumes</strong>
              <p>Reported drivers, sourced evidence, scenarios, and the view behind the decision.</p>
            </div>
            <div>
              <span>Watch</span>
              <strong>Return when the facts change</strong>
              <p>Keep the reason, next print, date, or policy band attached to the saved call.</p>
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
          <h2 className="landingSectionTitle">Choose the target before Dawo prices the route.</h2>
          <p className="landingSectionSub">
            Whether the decision is one holding or the whole portfolio, the destination comes first. Tax, timing, and execution become comparable only after Dawo knows what should change.
          </p>
          <div className="landingPathChoices" aria-label="Dawo decision workflow">
            <div><span>Understand</span><strong>Name the real decision</strong><small>One holding, a related cluster, or the whole portfolio mix.</small></div>
            <div><span>Decide</span><strong>Choose the destination</strong><small>Set the intended position size or target portfolio mix.</small></div>
            <div><span>Compare</span><strong>Price the route</strong><small>Compare lots, tax, timing, and execution without placing a trade.</small></div>
          </div>
          <div className="landingOutcomeGrid">
            <div className="landingOutcomePanel">
              <div className="landingProofLabel">After a target exists</div>
              <h3>Tax and timing become comparable.</h3>
              <CompareBars rows={SAMPLE_TAX_TIMING} label="Estimated all-in cost is $4,210 trimming today and $3,180 in 47 days" />
              <p>Figures come from the lots and rates supplied for the sample. Tax-cost maps are estimates, not tax advice.</p>
            </div>
            <div className="landingOutcomePanel landingOutcomeWatch">
              <div className="landingProofLabel">Record &amp; watch</div>
              <h3>Only changed facts come back.</h3>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotWarn" />
                <div><b>Next reported driver</b><p>Bring the decision back when the evidence crosses the saved bar.</p></div>
              </div>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotQuiet" />
                <div><b>No change on the rest</b><p>Dawo checks the record and keeps the daily list short.</p></div>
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
          <h2>See one portfolio decision from signal to watch.</h2>
          <p>Open the sample, choose a ranked finding, shape the target, compare the route, and see what Dawo keeps attached.</p>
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
