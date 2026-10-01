import { FaqAccordion, HashScroller } from "./LandingInteractive";
import { LandingNav } from "./LandingNav";
import { TrackedLandingLink } from "./TrackedLandingLink";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import { BuildBar, CompareBars } from "@/components/charts/Bars";
import { PRODUCT_CONTRACT } from "@/lib/productContract";
import { PUBLIC_FOOTER_LINKS } from "@/lib/publicNav";
import { TAX_PATH_REVIEW } from "@/lib/taxReviewStatus";

const PRICING_V2 = process.env.NEXT_PUBLIC_PRICING_V2 !== "0";

const HERO_HEADLINE = PRODUCT_CONTRACT.headline;
const HERO_PROMISE = PRODUCT_CONTRACT.audience;
const HERO_SUBCOPY = PRODUCT_CONTRACT.promise;

const SAMPLE_PORTFOLIO_PARTS = [
  { label: "META", value: "25.8%", pct: 25.8, swatch: "var(--text)" },
  { label: "TSM", value: "18.2%", pct: 18.2, swatch: "var(--accent)" },
  { label: "AAPL", value: "16.9%", pct: 16.9, swatch: "var(--tone-info)" },
  { label: "MSFT", value: "15.2%", pct: 15.2, swatch: "var(--tone-warn)" },
  { label: "Other", value: "23.9%", pct: 23.9, swatch: "var(--tone-good)" },
];

const SAMPLE_TAX_TIMING = [
  { label: "Trim today", value: "$4,210", amt: 4210, tone: "var(--tone-warn)" },
  { label: "In 47 days", value: "$3,180", amt: 3180, tone: "var(--accent)" },
];

const SAMPLE_DECISION_QUEUE = [
  {
    rank: "Most decision-changing",
    title: "Whole portfolio mix · $100K",
    insight: "No single holding explains the destination. Start with the mix you would own on purpose.",
    capital: "$100K",
    next: "Choose target mix",
    active: true,
  },
  {
    rank: "Priority 2",
    title: "META · 25.8%",
    insight: "The largest position deserves an intentional-size decision, with the company read and lots attached.",
    capital: "$25.8K",
    next: "Choose intentional size",
    active: false,
  },
  {
    rank: "Priority 3",
    title: "Growth style · 42.3%",
    insight: "Four holdings share a growth classification; measured correlation shows whether they also behave as one exposure.",
    capital: "$42.8K",
    next: "Examine the exposure",
    active: false,
  },
] as const;

const INPUT_LADDER_STEPS = [
  ["Rough position", "Ticker, approximate value, and any employer grants. Enough to see whether the position deserves a closer look."],
  ["Holdings upload", "A CSV, screenshot, or statement adds account and fund context without connecting a broker."],
  ["Tax lots and grants", "Dates, prices, and vesting detail turn the estimate into a lot-level cost map."],
  ["Read-only broker", "Keeps positions current after the value is clear. Dawo cannot trade or move money."],
];

const FAQS = [
  {
    q: "Who is Dawo for?",
    a: `${PRODUCT_CONTRACT.primaryCustomer} Dawo is most useful when individual holdings, employer equity, multiple accounts, currencies, or tax consequences make a portfolio decision consequential.`,
  },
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
    a: "You do not need one to explore the sample or run the quick check. An account saves your portfolio, views, targets, and revisit triggers. Dawo checks connected facts and scheduled reviews in Decisions > Monitor; external alerts are not yet part of the beta.",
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
    <div className="landingDecisionPreview" aria-label="Illustrative Dawo decision brief for a whole-portfolio decision">
      <div className="landingDecisionStages" aria-label="Decision workflow">
        <span className="is-active">Understand</span>
        <span>Decide</span>
        <span>Compare</span>
        <span>Record &amp; watch</span>
      </div>
      <div className="landingDecisionPreviewTop">
        <div>
          <span className="landingProofLabel">Live decision brief</span>
          <h2>Whole portfolio mix · $100K across 9 holdings.</h2>
        </div>
        <span className="landingDecisionBadge">Needs a target</span>
      </div>

      <div className="landingDecisionPreviewRow landingDecisionExposure">
        <div className="landingDecisionPreviewRowHead">
          <div>
            <span>Portfolio in scope</span>
            <strong>The destination is the whole mix; largest contributors are shown below</strong>
          </div>
          <b className="rd-num">$100K</b>
        </div>
        <BuildBar
          parts={SAMPLE_PORTFOLIO_PARTS}
          total=""
          label="META, TSM, AAPL, MSFT, and five other holdings make up the sample portfolio"
        />
      </div>

      <div className="landingDecisionPreviewGrid">
        <div className="landingDecisionPreviewFact landingExpectationFact">
          <span>Largest position</span>
          <strong>META is <b className="rd-num">25.8%</b> of the portfolio</strong>
          <small>The company read and tax lots stay attached when its size is examined.</small>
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
  return (
    <div className="landingWorkflowFocus">
      <div className="landingWorkflowVisual">
        <div className="landingDecisionQueue" aria-label="Illustrative Dawo decision queue ranked by portfolio impact">
          <div className="landingDecisionQueueHeader">
            <div>
              <span>Decision queue</span>
              <strong>Needs attention</strong>
            </div>
            <small>3 ranked decisions</small>
          </div>
          <div className="landingDecisionQueueGrid">
            {SAMPLE_DECISION_QUEUE.map((decision) => (
              <article className={`landingDecisionQueueCard${decision.active ? " is-active" : ""}`} key={decision.title}>
                <span className="landingDecisionQueueRank">{decision.rank}</span>
                <h3>{decision.title}</h3>
                <p>{decision.insight}</p>
                <div className="landingDecisionQueueFacts">
                  <div>
                    <span>Capital</span>
                    <strong className="rd-num">{decision.capital}</strong>
                  </div>
                  <div>
                    <span>Next</span>
                    <strong>{decision.next}</strong>
                  </div>
                </div>
                <a className="landingDecisionQueueAction" href="/demo">
                  Open decision <span aria-hidden>→</span>
                </a>
              </article>
            ))}
          </div>
        </div>
        <p>Illustrative sample portfolio. One queue, ranked by capital at stake and what can actually change.</p>
      </div>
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
                <span>Find the holdings and hidden bets driving your portfolio</span>
                <span>Backsolve what today&apos;s price already assumes</span>
                <span>Compare tax and execution costs and know what would change the decision</span>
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
          <h2 className="landingSectionTitle">Start with the portfolio, not a watchlist.</h2>
          <p className="landingSectionSub">
            Dawo groups related holdings, ranks the decisions with the most capital at stake, and opens the evidence only when it can change the call.
          </p>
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
              <p>{TAX_PATH_REVIEW.shortDisclosure} {TAX_PATH_REVIEW.actionDisclosure}</p>
            </div>
            <div className="landingOutcomePanel landingOutcomeWatch">
              <div className="landingProofLabel">Illustrative saved record</div>
              <h3>Changed facts and scheduled reviews come back.</h3>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotWarn" />
                <div><b>AVGO&apos;s saved growth stress rises above 40%</b><p>Bring the decision back when the diagnostic crosses the saved ceiling, then recheck the full model.</p></div>
              </div>
              <div className="landingBriefItem">
                <span className="landingBriefDot landingBriefDotQuiet" />
                <div><b>No saved threshold crossed</b><p>Keep the rest out of the daily list until the evidence changes.</p></div>
              </div>
            </div>
          </div>
        </section>

        <section id="ledger-proof" className="landingSection landingLedgerProof">
          <div className="landingLedgerCopy">
            <div className="landingProofLabel">Public Ledger</div>
            <h2>A read should be testable later.</h2>
            <p>Dawo seals the model stress before the outcome is known, then adds the next company print and market response. Validated, challenged, or still waiting, the record stays visible.</p>
            <a href="/ledger" className="landingHeroSecondary">Inspect the public ledger →</a>
          </div>
          <div className="landingLedgerExample" aria-label="Illustrative resolved Dawo ledger row">
            <div className="landingLedgerExampleHead">
              <div>
                <span className="landingProofLabel">Illustrative ledger row</span>
                <strong>NVDA · GAAP gross margin</strong>
              </div>
              <span className="landingLedgerStatus">Validated</span>
            </div>
            <div className="landingLedgerSequence" aria-label="How the illustrative read was checked">
              <div><span>1</span><small>At analysis</small><strong className="rd-num">72.0% stress level</strong><p>Sealed before the next print</p></div>
              <div><span>2</span><small>Next print</small><strong className="rd-num">74.0% reported</strong><p>The business cleared the saved stress</p></div>
              <div><span>3</span><small>Market response</small><strong className="rd-num">+8.3% in 5 days</strong><p>+5.6% versus SPY</p></div>
            </div>
            <p className="landingLedgerExampleNote">Example format with illustrative values. Live rows remain pending until the evidence arrives.</p>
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
