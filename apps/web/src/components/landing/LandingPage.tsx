import { FaqAccordion, HashScroller } from "./LandingInteractive";
import { LandingNav } from "./LandingNav";
import { TrackedLandingLink } from "./TrackedLandingLink";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import { BuildBar, CompareBars, Swatch } from "@/components/charts/Bars";
import { PRODUCT_CONTRACT } from "@/lib/productContract";
import { PUBLIC_FOOTER_LINKS } from "@/lib/publicNav";

// Beta access model — everything free, one line: anonymous vs account.
//
// Defaults ON, to match the backend's `BETA_ALL_FREE`. It was opt-in for one
// deploy and the two halves drifted immediately: the API was serving the beta
// model while this page still advertised "then Pro $19/mo" and pointed at the
// demo. A default that disagrees with the server is not a safe default, it is
// a lie with a flag on it.
//
// Set NEXT_PUBLIC_PRICING_V2=0 to fall back to the old copy — and set
// BETA_ALL_FREE=0 on the API in the same change, or they part company again.
const PRICING_V2 = process.env.NEXT_PUBLIC_PRICING_V2 !== "0";

const HERO_HEADLINE = PRODUCT_CONTRACT.headline;
const HERO_PROMISE = PRODUCT_CONTRACT.audience;
const HERO_SUBCOPY = PRODUCT_CONTRACT.promise;

// ─── The "plan half" demo data ───────────────────────────────────────────────
// One illustrative $420k portfolio runs through all three sections below, so
// the numbers stay consistent when a reader adds them up: a 41.5% all-in stake
// in ACME (§1), a mix to move it toward (§2), and what that move costs (§3).
// Every figure is demonstration-only and each section says so beneath the card.
// The exposure is a BUILD (broker + unvested + funds = all in), so it is drawn
// as one stacked bar on a 0–100% track: the reader sees the three parts add up
// and how much of the whole portfolio the one bet is. The figures under it are
// the parts, not running totals — 22.0 + 16.4 + 3.1 = 41.5.
const DEMO_EXPOSURE_PARTS = [
  { label: "Broker shows", value: "22.0%", pct: 22.0, swatch: "var(--accent)" },
  { label: "Unvested grants", value: "+16.4%", pct: 16.4, swatch: "var(--tone-warn)" },
  { label: "Through your funds", value: "+3.1%", pct: 3.1, swatch: "var(--bars-warn-soft)" },
];
const DEMO_MIX = [
  { label: "Global equity", pct: 68 },
  { label: "Government bonds", pct: 14 },
  { label: "Gold", pct: 10 },
  { label: "Cash", pct: 8 },
];

// "What it lived through" is three named drawdowns, so it is drawn as three
// bars: depth on one shared scale, and beside each the time back to even. The
// deepest (2008, −31%, 4.5 years) is the figure the card used to state alone.
const DEMO_MIX_OUTCOMES = [
  { label: "Per year, 1970–2025", value: "+7.2%", tone: null as string | null },
  { label: "Deepest fall", value: "−31%", tone: "var(--tone-bad)" },
];
const DEMO_DRAWDOWNS = [
  { year: "1973", depth: 27, back: "3.8 yrs" },
  { year: "2008", depth: 31, back: "4.5 yrs" },
  { year: "2022", depth: 11, back: "1.6 yrs" },
];
const DRAWDOWN_SCALE = 35;

/** The three lots behind the tax figure: the order is cheapest gain first. */
const DEMO_LOTS = [
  { lot: "Jun 2025", shares: "120 sh", gain: "$1,900", tax: "$700", note: "short-term · long-term in 47 days" },
  { lot: "Jan 2024", shares: "180 sh", gain: "$6,100", tax: "$1,220", note: "long-term" },
  { lot: "Mar 2021", shares: "200 sh", gain: "$12,700", tax: "$2,220", note: "long-term" },
];

// The one choice the tax figure turns on: sell today, or after the two
// short-term lots cross into long-term treatment. Two bars on one scale.
const DEMO_TAX_TIMING = [
  { label: "Sell today", value: "$4,210", amt: 4210, tone: "var(--tone-warn)" },
  { label: "In 47 days", value: "$3,180", amt: 3180, tone: "var(--accent)" },
];
const DEMO_TAX = [
  { label: "You would sell", value: "$69,000", tone: null as string | null },
  { label: "Realised gain", value: "$20,700", tone: null as string | null },
  { label: "Estimated tax", value: "$4,140", tone: "var(--tone-warn)" },
  { label: "All in", value: "$4,210", tone: "var(--tone-warn)" },
];

const DECISION_DOORS = [
  {
    title: "Should I sell my RSUs?",
    body: "Count vested shares, unvested grants, salary exposure and fund-through holdings before the sell-or-hold question turns emotional.",
    href: "#manual-check",
  },
  {
    title: "What would it cost to diversify?",
    body: "Pick a target weight and see the lots, gains, tax estimate and timing cliffs before you choose a path.",
    href: "#manual-check",
  },
  {
    title: "What would make me revisit?",
    body: "Write the driver, print, vest date or policy band that should bring the decision back later.",
    href: "#manual-check",
  },
];

const INPUT_LADDER_STEPS = [
  ["Rough position", "Ticker, size and employer grant amount. Enough to see whether concentration is the issue."],
  ["Holdings upload", "CSV, screenshot or statement. Better exposure, funds and account context."],
  ["Tax lots and grants", "Dates, prices and vesting schedule. The tax-cost map becomes lot-level."],
  ["Read-only broker", "Only after value is clear. Keeps positions current and cannot trade or move money."],
];

const DECISION_PATHS = [
  ["Hold", "No sale. Exposure stays high, so Dawo attaches the thesis and the print that would challenge it."],
  ["Trim now", "Exposure falls today. The map shows the lots used, realised gain, estimated tax and drag on the amount moved."],
  ["Trim later", "Exposure remains longer. Dawo shows whether a near-term tax date changes the arithmetic materially."],
];

const EVENT_TRIGGERS = [
  ["Vest date", "New shares land and reset the concentration."],
  ["Long-term date", "The same sale can cost a different amount after the lot crosses treatment."],
  ["Driver print", "The company reports the metric your view depends on."],
  ["Policy band", "A name or asset class drifts outside the rule you wrote."],
  ["Year-end", "Tax windows and realised gains become worth reviewing."],
  ["Life change", "Employer, residence, horizon or cash needs changed the reason."],
];

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What does Dawo cost?", a: "Nothing, during beta. Every part of it is free - the research, the strategy lab, the portfolio work, and the tax-aware cost maps for moves you choose to test. No credit card, no trial clock, no feature held back for a paid tier. There will be a paid plan eventually, and we haven't settled what sits in it; what we can say is that we're not going to take away something you're already relying on." },
  { q: "Why do I need an account?", a: "So Dawo can save your work. The strategy lab and the portfolio check both run without one. An account stores the things that are yours - a saved mix, a target allocation, a decision you recorded - and lets Dawo work from your actual holdings. The email address is used to notify you when something you decided to watch actually changes." },
  { q: "How is this different from sell-side research?", a: "Sell-side research covers the names a desk covers, for institutional clients, and hands you a rating and a price target. Dawo works on what you actually own, and instead of a rating it gives you the evidence: what today's price needs from the drivers the company reports, where the filings and calls lean, each figure dated and one click from its source. The view is yours to write, and Dawo keeps the record and tells you when a print changes it." },
  { q: "Will Dawo tell me what stocks to buy?", a: "No. Dawo does not hand out buy or sell signals, and it does not give you a verdict to adopt. It shows what today's price needs from the drivers the company reports, where the evidence leans, and what would change the picture. You write down what you believe; Dawo keeps the record and tells you when the facts change." },
  { q: "Can I take my research with me?", a: "Yes. Export any read as a Markdown or PDF memo with its sources intact, and import your own spreadsheet model so Dawo can reconcile it against the drivers and reprice the difference." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic's Claude models — several of them, matched to the job. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together." },
];
const LANDING_FAQS = FAQS.slice(0, 5);

// 2026-06-18 — real tickers on the hero (founder decision). Each card is an
// ILLUSTRATIVE research example: real names so the output reads as genuine, but
// the figures are for demonstration only and are NOT a live call or advice (the
// disclaimer + thesis prefix make this explicit). Run Dawo live for the current
// view on any ticker.
// Health tiles carry an inline plain-English gloss in the detail line.
// Illustrative daily brief. Real tickers, demonstration
// figures only (matching the hero) — not a live call or advice.
// The comparison that matters. This used to be "vs ChatGPT", which anchored
// the reader on cheap; the alternative they are weighing is paying a slice of
// everything they own, which anchors on thousands a year.
//
// The column is the FEE MODEL, not the professional. Two reasons: a reader
// whose adviser charges 0.5% or a flat fee can falsify a point estimate from
// their own statement, on the one page that promises every claim is sourced;
// and naming the role edges toward marketing the product as an adviser
// substitute, which is not a claim this product should make.
//
// The range is sourced — see FEE_SOURCE below. Do not restate it as a single
// number without updating that citation.
const FEE_SOURCE = {
  text: "Advice is usually charged as a percentage of what you own. The 2026 State of Financial Planning Fees study puts the average bundled AUM fee at 0.96%; flat-fee and lower-cost models exist too.",
  href: "https://resources.envestnet.com/whitepapers/2026-state-of-financial-planning-fees",
  label: "2026 State of Financial Planning Fees",
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

function FigRow({ figs }: { figs: { label: string; value: string; tone: string | null; swatch?: string }[] }) {
  return (
    <div className="landingFigs">
      {figs.map((f) => (
        <div key={f.label}>
          <div className="landingFigLabel">
            {f.swatch ? <Swatch color={f.swatch} /> : null}
            {f.label}
          </div>
          <div className="landingFigValue rd-num" style={f.tone ? { color: f.tone } : undefined}>{f.value}</div>
        </div>
      ))}
    </div>
  );
}

/** Three drawdowns on one depth scale, with the time back to even beside each. */
function DrawdownChart({ rows, scale, label }: { rows: { year: string; depth: number; back: string }[]; scale: number; label: string }) {
  return (
    <div className="landingDd" role="img" aria-label={label}>
      {rows.map((r) => (
        <div key={r.year} className="landingDdRow">
          <span className="landingDdYear rd-num">{r.year}</span>
          <span className="landingDdTrack"><span className="landingDdFill" style={{ width: `${(r.depth / scale) * 100}%` }} /></span>
          <span className="landingDdVal rd-num">−{r.depth}%</span>
          <span className="landingDdBack">back to even in <b className="rd-num">{r.back}</b></span>
        </div>
      ))}
    </div>
  );
}

// Static, no-network render of the daily brief — the hero artifact.
// `compact` (hero use) drops the "What changed" block for vertical balance and
// fits the brief into the hero's right column. Token-only; illustrative data.
// ─── Server Component ───────────────────────────────────────────────────────

export function LandingPage() {
  return (
    <div className="landing">
      <HashScroller />

      {/* ── Nav ─────────────────────────────────────────────────── */}
      <LandingNav current="home" />

      <main>
      {/* ── Hero: product proof first ─────────────────────────────────── */}
      <section className="landingSection landingHero">
        <div className="landingHeroGrid">
          <div className="landingHeroCopy">
            <h1 className="landingH1 landingH1Lean">
              <span className="landingHeroHeadlinePrimary">{HERO_HEADLINE}</span>
              <span className="landingHeroHeadlineSecondary">{HERO_PROMISE}</span>
            </h1>
            <p className="landingSub">{HERO_SUBCOPY}</p>
            <div className="landingHeroProofs" aria-label="What Dawo checks">
              <span>Finds hidden concentration</span>
              <span>Maps lot-level tax cost</span>
              <span>Watches the decision trigger</span>
            </div>
            <div className="landingCtas">
              <TrackedLandingLink href="/demo#tax-cost-map" className="landingCtaPrimary" event={{ source: "hero", intent: "tax_cost_map" }}>
                Run a sample concentration check
              </TrackedLandingLink>
              <TrackedLandingLink href="/signup" className="landingHeroSecondary" event={{ source: "hero", intent: "signup" }}>
                or create a free account →
              </TrackedLandingLink>
            </div>
            <p className="landingHeroFineprint">
              {PRICING_V2
                ? "Free during beta · Read-only broker access · Not financial advice"
                : "Free during beta · Read-only broker access · Not financial advice"}
            </p>
            <div className="landingHeroCredential">
              Best Project — Product Faculty AI PM Demo Day · judged by OpenAI, Anthropic &amp; Menlo Ventures
            </div>
          </div>

          <div className="landingHeroVisual">
            <div className="landingHeroFrame">
              <picture className="landingHeroPicture">
                <source media="(max-width: 700px)" srcSet="/dawo-landing-hero-mobile.png" />
                <img
                  src="/dawo-landing-hero.png"
                  alt="Dawo product screen showing portfolio exposure, price-implied ticker research, and a tax-cost map."
                  width="2200"
                  height="1447"
                  className="landingHeroImg"
                />
              </picture>
            </div>
            <p className="landingHeroVisualCaption">
              Demo flow visual: portfolio exposure, price-needs research, and a tax-cost path. Figures are illustrative.
            </p>
          </div>
        </div>
        {/* The trust strip: three facts, one line each, where a logo bar would go. */}
        <ul className="landingTrustStrip" aria-label="how Dawo works">
          {[
            ["Inputs are sourced; model outputs are labeled.", "Reported data is dated from filings, calls and market feeds. Price-needs and scenarios are Dawo math, shown separately."],
            ["Read-only by design.", "Dawo can see your positions. It can never place a trade or move money."],
            ["Never used to train AI.", "Your portfolio produces your analysis and nothing else. No ads, no data sales."],
          ].map(([lead, rest]) => (
            <li key={lead}>
              <svg aria-hidden width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="landingTrustMark"><path d="M20 6 9 17l-5-5" /></svg>
              <span><strong>{lead}</strong> {rest}</span>
            </li>
          ))}
        </ul>
      </section>

      <section id="quick-check" className="landingSection landingQuickCheckSection">
        <div className="landingSectionSplit">
          <div>
            <h2 className="landingSectionTitle">Start with the decision in front of you.</h2>
            <p className="landingSectionSub landingSectionSubLeft">
              Dawo is most useful when one position has become large enough that a casual rule of thumb feels expensive.
              Pick the question, add only the data needed, then decide whether it deserves a deeper read.
            </p>
          </div>
          <div className="landingQualification">
            <div className="landingProofLabel">Best fit</div>
            <p>
              Taxable holdings, RSUs, ESPP, options, concentrated employer stock, or large unrealised gains.
              If you only want a generic ticker page, the free reads are enough.
            </p>
          </div>
        </div>
        <div className="landingDoorGrid">
          {DECISION_DOORS.map((door) => (
            <TrackedLandingLink
              key={door.title}
              href={door.href}
              className="landingDoorCard"
              event={{ source: "decision_door", intent: door.title }}
            >
              <strong>{door.title}</strong>
              <span>{door.body}</span>
              <em>Run check →</em>
            </TrackedLandingLink>
          ))}
        </div>
        <ManualConcentrationCheck />
      </section>

      {/* ── Product workflow: what a new user actually does in Dawo ── */}
      <section id="portfolio" className="landingSection">
        <h2 className="landingSectionTitle">Get the exposure shock first.</h2>
        <p className="landingSectionSub">
          Dawo looks through holdings, funds, grants, and tax lots so research starts from your
          real exposure, not a generic ticker page.
        </p>
        <div className="landingWorkflowGrid">
          <div className="landingProofCard landingProductPanel">
            <div className="landingProductTop">
              <div>
                <div className="landingProofLabel">Portfolio</div>
                <p className="landingProofLead">Largest all-in exposure</p>
              </div>
              <strong className="rd-num">41.5%</strong>
            </div>
            <BuildBar parts={DEMO_EXPOSURE_PARTS} total="41.5%" label="ACME: 22.0% at the broker, 16.4% unvested, 3.1% through funds, 41.5% all in" />
            <div className="landingProductRows">
              <div><span>Broker position</span><b className="rd-num">22.0%</b></div>
              <div><span>Unvested grants</span><b className="rd-num">+16.4%</b></div>
              <div><span>Through funds</span><b className="rd-num">+3.1%</b></div>
              <div><span>Tax-cost map</span><b>ready</b></div>
            </div>
          </div>
          <div className="landingProofCard landingProductPanel">
            <div className="landingProofLabel">How the product starts</div>
            <div className="landingDecisionStack">
              <div>
                <span>1</span>
                <p><strong>The question</strong> Sell, hold, diversify, wait, or write a rule.</p>
              </div>
              <div>
                <span>2</span>
                <p><strong>The lightest input</strong> Rough position, upload, lots, grants, then broker if useful.</p>
              </div>
              <div>
                <span>3</span>
                <p><strong>The first finding</strong> Broker weight, all-in exposure, and whether the cost map is ready.</p>
              </div>
              <div>
                <span>4</span>
                <p><strong>The trigger</strong> The event, print, tax date, or policy band worth watching.</p>
              </div>
            </div>
            <p className="landingProofNote">
              The point is not another dashboard. It is the shortest route to the next expensive decision.
            </p>
          </div>
        </div>
        <p className="landingDemoDisclaimer">
          Illustrative portfolio. Yours runs on connected read-only accounts, CSV upload, or positions you enter.
        </p>
      </section>

      <section id="research" className="landingSection">
        <h2 className="landingSectionTitle">Use research after the position matters.</h2>
        <p className="landingSectionSub">
          For a holding or ticker you choose to inspect, Dawo shows what the current price already assumes, which
          reported drivers matter, and what evidence supports or challenges each one.
        </p>
        <div className="landingWorkflowGrid">
          <div>
            <div className="landingChatWrap">
              <div className="landingChatBubbleUser">
                Is NVDA still worth holding after the run-up, or is it priced for perfection?
              </div>
              <div className="landingChatBubbleBot">
                <div className="landingProofLabel" style={{ marginBottom: 6 }}>The read</div>
                <div>
                  The price needs data-center revenue to grow about <strong>+24%</strong> a year
                  against a +40% trend; the last print was +117%. With the rest of the model at
                  trend, no other line can reach the price on its own.
                </div>
                <div className="landingEvidenceLine">
                  <span>Evidence</span>
                  <b style={{ color: "var(--tone-good)" }}>14 for</b>
                  <b style={{ color: "var(--tone-bad)" }}>9 against</b>
                  <em>3 sources</em>
                </div>
              </div>
            </div>
            <div className="landingChatPills">
              <span className="landingChatPill">Show me the claims</span>
              <span className="landingChatPill">Stress the bear case</span>
              <span className="landingChatPill">Reprice my assumption</span>
            </div>
          </div>
          <div className="landingProofCard landingProductPanel">
            <div className="landingProofLabel">Bull and bear, side by side</div>
            <div className="landingCaseGrid">
              <div className="landingCase landingCaseBear">
                <span>Bear case</span>
                <p>Custom silicon, export limits, and supply bottlenecks cap the data-center ramp.</p>
              </div>
              <div className="landingCase landingCaseBull">
                <span>Bull case</span>
                <p>Backlog, cloud capex, and secured power keep demand ahead of available supply.</p>
              </div>
            </div>
            <table className="landingStressTable" aria-label="price needs by driver">
              <thead><tr><th>Driver</th><th className="num">Trend</th><th className="num">Price needs</th></tr></thead>
              <tbody>
                <tr><td>Data center revenue</td><td className="rd-num">+40%</td><td className="rd-num" style={{ color: "var(--accent-text)" }}>+24%</td></tr>
                <tr><td>Gross margin</td><td className="rd-num">75%</td><td className="rd-num">72%</td></tr>
                <tr><td>Gaming revenue</td><td className="rd-num">+8%</td><td className="rd-num">can&apos;t reach alone</td></tr>
              </tbody>
            </table>
            <p className="landingProofNote">
              Dawo does not hand you a rating. It gives you the math, the evidence, and a place to write your own view.
            </p>
          </div>
        </div>
      </section>

      <section id="plan" className="landingSection">
        <h2 className="landingSectionTitle">Compare hold, trim now, and trim later.</h2>
        <p className="landingSectionSub">
          Change the target, see the lot-level tax cost, timing trade-off, concentration impact,
          and route from today&apos;s holdings to the policy you choose to write.
        </p>
        <div className="landingDecisionPathGrid" aria-label="decision paths">
          {DECISION_PATHS.map(([title, body]) => (
            <article key={title} className="landingDecisionPathCard">
              <div className="landingProofLabel">{title}</div>
              <p>{body}</p>
            </article>
          ))}
        </div>
        <div className="landingPlanGrid">
          <div>
            <div className="landingProofCard">
              <div className="landingProofLabel">Your policy</div>
              {DEMO_MIX.map((m) => (
                <div key={m.label} className="landingMixRow">
                  <div className="landingMixTop"><span>{m.label}</span><b>{m.pct}%</b></div>
                  <div className="landingMixTrack"><div className="landingMixFill" style={{ width: `${m.pct}%` }} /></div>
                </div>
              ))}
            </div>
            <div className="landingProofCard">
              <div className="landingProofLabel">What this shape lived through</div>
              <FigRow figs={DEMO_MIX_OUTCOMES} />
              <DrawdownChart rows={DEMO_DRAWDOWNS} scale={DRAWDOWN_SCALE} label="Drawdowns of this mix: 1973 -27%, back to even in 3.8 years; 2008 -31%, 4.5 years; 2022 -11%, 1.6 years" />
            </div>
          </div>
          <div>
            <div className="landingProofCard">
              <div className="landingProofLabel">Tax-cost map · ACME 41.5% → 25%</div>
              <FigRow figs={DEMO_TAX} />
              <table className="landingStressTable landingLotsTable" aria-label="lots sold, cheapest gain first">
                <thead><tr><th>Lot</th><th className="num">Sold</th><th className="num">Gain</th><th className="num">Tax</th><th>Treatment</th></tr></thead>
                <tbody>
                  {DEMO_LOTS.map((l) => (
                    <tr key={l.lot}>
                      <td style={{ fontWeight: 500 }}>{l.lot}</td>
                      <td className="rd-num">{l.shares}</td>
                      <td className="rd-num">{l.gain}</td>
                      <td className="rd-num" style={{ color: "var(--tone-warn)" }}>{l.tax}</td>
                      <td style={{ color: "var(--muted)", fontSize: "0.72rem" }}>{l.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="landingProofLabel" style={{ marginTop: 14 }}>All-in cost, by when you sell</div>
              <CompareBars rows={DEMO_TAX_TIMING} label="All-in cost: $4,210 selling today, $3,180 in 47 days when two lots turn long-term" />
              <p className="landingProofNote">
                Nothing is sold and nothing is recommended. You see the cost before you decide.
              </p>
            </div>
          </div>
        </div>
        <p className="landingDemoDisclaimer">
          Illustrative figures. Tax-cost maps are estimates from your own lots, not tax advice.
        </p>
      </section>

      <section id="brief" className="landingSection">
        <h2 className="landingSectionTitle">Then let Dawo wake up only when it matters.</h2>
        <p className="landingSectionSub">
          Most mornings, nothing needs action. When a filing, print, rating move, or price change
          touches something you decided, Dawo brings it back with the source and the reason.
        </p>
        <div className="landingWorkflowGrid landingWorkflowGridTight">
          <div className="landingProofCard landingDailyBriefCard">
            <div className="landingProductTop">
              <div>
                <div className="landingProofLabel">Daily brief</div>
                <p className="landingProofLead">One thesis needs a look.</p>
              </div>
              <strong>Open</strong>
            </div>
            <div className="landingBriefItem">
              <span className="landingBriefDot landingBriefDotWarn" />
              <div><b>NVDA data-center print</b><p>Still above the price-needed bar; gross margin watch unchanged.</p></div>
            </div>
            <div className="landingBriefItem">
              <span className="landingBriefDot" />
              <div><b>MSFT cloud revenue</b><p>Latest reported growth landed inside your watch range.</p></div>
            </div>
            <div className="landingBriefItem">
              <span className="landingBriefDot landingBriefDotQuiet" />
              <div><b>No action on the rest</b><p>Dawo checked the portfolio and kept the list short.</p></div>
            </div>
          </div>
          <div className="landingProofCard landingProductPanel">
            <div className="landingProofLabel">What stays attached</div>
            <div className="landingDecisionStack">
              <div><span>✓</span><p><strong>Your view</strong> The decision you wrote down, not a model verdict.</p></div>
              <div><span>✓</span><p><strong>The condition</strong> The print, filing, or driver that would change it.</p></div>
              <div><span>✓</span><p><strong>The source</strong> The dated evidence that triggered the revisit.</p></div>
            </div>
          </div>
        </div>
        <div className="landingEventGrid" aria-label="events Dawo can watch">
          {EVENT_TRIGGERS.map(([title, body]) => (
            <div key={title} className="landingEventItem">
              <strong>{title}</strong>
              <span>{body}</span>
            </div>
          ))}
        </div>
      </section>

      <section id="trust-ladder" className="landingSection">
        <h2 className="landingSectionTitle">Earn trust in steps.</h2>
        <p className="landingSectionSub">
          Broker access is not the front door. Start with the least data that can answer the question, then add precision only when the estimate deserves it.
        </p>
        <div className="landingInputLadder">
          {INPUT_LADDER_STEPS.map(([title, body], index) => (
            <div key={title} className="landingInputStep">
              <span className="rd-num">{index + 1}</span>
              <div>
                <strong>{title}</strong>
                <p>{body}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section id="more" className="landingSection">
        <h2 className="landingSectionTitle">The product, in plain terms.</h2>
        <div className="landingFeatureGrid">
          {[
            ["Portfolio", "True exposure, performance, holdings, health, stress, and open questions."],
            ["Research", "Ticker reads with price-needs math, driver evidence, sources, and scenarios."],
            ["Plan", "A target allocation, why it exists, and the path from today to that policy."],
            ["Tax-cost map", "Lot-level estimated tax and timing trade-offs for moves you choose to test."],
            ["Daily brief", "Only the changes that touched your holdings, views, or watches."],
            ["Ask Dawo", "A chat layer that can explain, challenge, and navigate the workbench."],
          ].map(([title, body]) => (
            <div key={title} className="landingFeatureCard">
              <div className="landingProofLabel">{title}</div>
              <p>{body}</p>
            </div>
          ))}
        </div>
        <div className="landingDeskFoot">
          <p className="landingDemoDisclaimer" style={{ margin: 0 }}>
            {FEE_SOURCE.text}{" "}
            <a href={FEE_SOURCE.href} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>{FEE_SOURCE.label}</a>.
          </p>
          <p className="landingDemoDisclaimer" style={{ margin: 0 }}>
            Dawo is not a financial adviser, has no discretion over your portfolio, and executes nothing. It is research, not advice.
          </p>
          <a href="/methodology" className="landingHeroSecondary">How a read is made →</a>
        </div>
      </section>

      {/* ── FAQ ───────────────────────────────────────────────── */}
      <section id="faq" className="landingSection">
        <h2 className="landingSectionTitle">Frequently asked questions</h2>
        <FaqAccordion faqs={LANDING_FAQS} />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "FAQPage",
              mainEntity: LANDING_FAQS.map((f) => ({
                "@type": "Question",
                name: f.q,
                acceptedAnswer: { "@type": "Answer", text: f.a },
              })),
            }),
          }}
        />
      </section>

      {/* ── Final CTA ─────────────────────────────────────────── */}
      <section className="landingSection" style={{ textAlign: "center", padding: "48px 24px 56px" }}>
        <h2 style={{ fontSize: "1.4rem", fontWeight: 600, color: "var(--text)", marginBottom: 8 }}>
          See the workflow on a sample portfolio.
        </h2>
        <p className="landingSectionSub" style={{ marginBottom: 22 }}>
          Start from holdings, open the cost map, compare paths, and see what Dawo would watch next.
        </p>
        <div style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
          <TrackedLandingLink href="/demo#tax-cost-map" className="landingCtaPrimary" event={{ source: "final_cta", intent: "tax_cost_map" }}>
            Run the sample check
          </TrackedLandingLink>
          <TrackedLandingLink href="/signup" className="landingHeroSecondary" event={{ source: "final_cta", intent: "signup" }}>
            Create a free account →
          </TrackedLandingLink>
        </div>
      </section>
      </main>

      {/* ── Footer ────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterCredential" style={{ marginBottom: 14, fontWeight: 600 }}>
          🏆 Best Project — Product Faculty AI PM Demo Day · judged by OpenAI, Anthropic &amp; Menlo Ventures
        </div>
        <div className="landingFooterLinks">
          {PUBLIC_FOOTER_LINKS.map((link) => (
            <a key={link.href} href={link.href}>{link.label}</a>
          ))}
        </div>
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
        <div className="landingFooterBeta">
          <span className="landingFooterBetaTag">BETA</span>
          <span>{PRICING_V2 ? "Free during beta · Read-only broker access · Not financial advice" : "Read-only broker access · Not financial advice"}</span>
          <a href="/contact" className="landingFooterBetaLink">Send feedback →</a>
        </div>
        <p className="landingDisclaimer">
          Dawo provides data-driven investment research for informational and educational purposes only.
          Nothing on this site constitutes investment advice, financial advice, or any form of professional guidance.
          Always conduct your own research and consult a qualified financial advisor before making investment decisions.
          Past performance does not guarantee future results. Investing involves risk, including possible loss of principal.
        </p>
      </footer>
    </div>
  );
}
