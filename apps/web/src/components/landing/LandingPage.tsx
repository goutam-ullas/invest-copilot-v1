import { FaqAccordion, HashScroller, HeroDriverPlay } from "./LandingInteractive";
import { LandingNav } from "./LandingNav";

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
  { label: "Through your funds", value: "+3.1%", pct: 3.1, swatch: "var(--landing-swatch-warn-soft)" },
];
const DEMO_EXPOSURE = [
  ...DEMO_EXPOSURE_PARTS.map((p) => ({ label: p.label, value: p.value, tone: null as string | null, swatch: p.swatch })),
  { label: "All in", value: "41.5%", tone: "var(--tone-warn)", swatch: undefined },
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

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What does Dawo cost?", a: "Nothing, during beta. Every part of it is free - the research, the strategy lab, the portfolio work, the tax-aware transition path. No credit card, no trial clock, no feature held back for a paid tier. There will be a paid plan eventually, and we haven't settled what sits in it; what we can say is that we're not going to take away something you're already relying on." },
  { q: "Why do I need an account?", a: "So Dawo can save your work. The strategy lab and the portfolio check both run without one. An account stores the things that are yours - a saved mix, a target allocation, a decision you recorded - and lets Dawo work from your actual holdings. The email address is used to notify you when something you decided to watch actually changes." },
  { q: "How is this different from sell-side research?", a: "Sell-side research covers the names a desk covers, for institutional clients, and hands you a rating and a price target. Dawo works on what you actually own, and instead of a rating it gives you the evidence: what today's price needs from the drivers the company reports, where the filings and calls lean, each figure dated and one click from its source. The view is yours to write, and Dawo keeps the record and tells you when a print changes it." },
  { q: "Will Dawo tell me what stocks to buy?", a: "No. Dawo does not hand out buy or sell signals, and it does not give you a verdict to adopt. It shows what today's price needs from the drivers the company reports, where the evidence leans, and what would change the picture. You write down what you believe; Dawo keeps the record and tells you when the facts change." },
  { q: "Can I take my research with me?", a: "Yes. Export any read as a Markdown or PDF memo with its sources intact, and import your own spreadsheet model so Dawo can reconcile it against the drivers and reprice the difference." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic's Claude models — several of them, matched to the job. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together." },
];

// 2026-06-18 — real tickers on the hero (founder decision). Each card is an
// ILLUSTRATIVE research example: real names so the output reads as genuine, but
// the figures are for demonstration only and are NOT a live call or advice (the
// disclaimer + thesis prefix make this explicit). Run Dawo live for the current
// view on any ticker.
// Health tiles carry an inline plain-English gloss in the detail line.
// Illustrative daily brief (the "Today" surface). Real tickers, demonstration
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
            {f.swatch ? <i className="landingSwatch" style={{ background: f.swatch }} aria-hidden /> : null}
            {f.label}
          </div>
          <div className="landingFigValue rd-num" style={f.tone ? { color: f.tone } : undefined}>{f.value}</div>
        </div>
      ))}
    </div>
  );
}

/** One stacked bar on a 0–100% track: the parts of a position add up in front of the reader. */
function BuildBar({ parts, total, label }: { parts: { label: string; pct: number; swatch: string }[]; total: string; label: string }) {
  const sum = parts.reduce((a, p) => a + p.pct, 0);
  return (
    <div className="landingBuild" role="img" aria-label={label}>
      <div className="landingBuildTrack">
        {parts.map((p) => (
          <span key={p.label} className="landingBuildSeg" style={{ width: `${p.pct}%`, background: p.swatch }} title={`${p.label} ${p.pct}%`} />
        ))}
        <span className="landingBuildTotal rd-num" style={{ left: `${sum}%` }}>{total}</span>
      </div>
      <div className="landingBuildAxis" aria-hidden><span>0%</span><span>of the whole portfolio</span><span>100%</span></div>
    </div>
  );
}

/** Two (or a few) amounts on one scale — a plain comparison, largest sets the scale. */
function CompareBars({ rows, label }: { rows: { label: string; value: string; amt: number; tone: string }[]; label: string }) {
  const max = Math.max(...rows.map((r) => r.amt));
  return (
    <div className="landingCmp" role="img" aria-label={label}>
      {rows.map((r) => (
        <div key={r.label} className="landingCmpRow">
          <span className="landingCmpLabel">{r.label}</span>
          <span className="landingCmpTrack"><span className="landingCmpFill" style={{ width: `${(r.amt / max) * 100}%`, background: r.tone }} /></span>
          <span className="landingCmpVal rd-num">{r.value}</span>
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

// Static, no-network render of the "Today" surface — the hero artifact.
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
      {/* ── Hero: the product above the fold ──
          One short claim, one sentence, and the live driver table beside it.
          The table is the demo: a visitor types a rate and sees the reprice
          before signing up for anything. It is not a screenshot — the guard
          test bans decoration in the hero, and this is the thing itself. */}
      <section className="landingSection landingHero landingHeroWithLive">
        <div className="landingHeroGrid landingHeroGridLive">
          <div>
            <h1 className="landingH1 landingH1Lean">
              Your investments deserve their own analyst. And <span style={{ color: "var(--accent)" }}>evidence you can check.</span>
            </h1>
            <p className="landingSub landingSubLean">
              Dawo shows what you really own and what each stock&apos;s price already expects from the business.
              It lets you build the portfolio you mean to hold, see how that mix fared through past markets, and
              price what reaching it would cost in tax. You write down what you believe; Dawo keeps the record
              and tells you when the facts change.
            </p>
            <div className="landingCtas">
              <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
              <a href="/signup" className="landingHeroSecondary">or create a free account →</a>
            </div>
          </div>
          <div className="landingHeroLive">
            <HeroDriverPlay />
            <p className="landingDemoDisclaimer" style={{ textAlign: "left", marginTop: 8 }}>
              Illustrative read for one name; figures are the demo&apos;s on the day shown. Yours runs on the current filings.
            </p>
          </div>
        </div>
        {/* The trust strip: three facts, one line each, where a logo bar would go. */}
        <ul className="landingTrustStrip" aria-label="how Dawo works">
          {[
            ["Every number is a print.", "Dated, from the filing, one click to its sentence. No model writes a number."],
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

      {/* ── True exposure: the thing a broker statement cannot tell you ──
          Leads the page because it is the one number that makes this reader
          act, and because no statement they already have shows it. */}
      <section id="exposure" className="landingSection">
        <h2 className="landingSectionTitle">Your broker is understating your biggest bet.</h2>
        <p className="landingSectionSub">
          Your portfolio wasn&apos;t designed. It accumulated — shares from work, a few names you
          picked, an index fund because you were supposed to. Your broker reports what has vested.
          It cannot see what is still vesting, and it does not look inside your index fund.
        </p>
        <div style={{ maxWidth: 760, margin: "24px auto 0" }}>
          <div className="landingProofCard">
            <div className="landingProofLabel">Your largest position</div>
            <p className="landingProofLead">
              Your broker shows 22% in ACME. Unvested grants take it to 38%. Your funds hold another 3.1%.
            </p>
            <BuildBar parts={DEMO_EXPOSURE_PARTS} total="41.5%" label="ACME: 22.0% at the broker, 16.4% unvested, 3.1% through funds, 41.5% all in" />
            <FigRow figs={DEMO_EXPOSURE} />
            <p className="landingProofNote">Your salary and 41% of your savings are the same bet.</p>
          </div>
          <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>
            Illustrative $420k portfolio. Yours runs on your actual holdings and the grants you enter.
          </p>
        </div>
      </section>

      {/* ── The plan half: decide the mix, then price the move to it ──
          Two peers, matching the portfolio/Today pair further down. */}
      <section id="plan" className="landingSection">
        <div className="landingPlanGrid">
          {/* Left — the strategy lab */}
          <div>
            <h2 className="landingColTitle">Decide what it should be, and write down why.</h2>
            <p className="landingColSub">
              Start from your own mix, not a blank page. Move the weights and see what that shape
              lived through — 1973, 2008, 2022 — measured over the window the data honestly
              supports, and told plainly when that window is shorter than you&apos;d like.
            </p>
            <div className="landingProofCard">
              <div className="landingProofLabel">Your mix</div>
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
              <DrawdownChart rows={DEMO_DRAWDOWNS} scale={DRAWDOWN_SCALE} label="Drawdowns of this mix: 1973 −27%, back to even in 3.8 years; 2008 −31%, 4.5 years; 2022 −11%, 1.6 years" />
              <p className="landingProofNote">
                When one looks right, freeze it as your policy — the document you keep, re-read in
                two years, and hand to whoever has to decide for you.
              </p>
            </div>
            <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>
              Illustrative mix and outcomes. Yours are measured over the window your own holdings cover.
            </p>
          </div>

          {/* Right — the tax-aware path */}
          <div>
            <h2 className="landingColTitle">The reason it stays that way is the tax. Here&apos;s the number.</h2>
            <p className="landingColSub">
              Lot by lot, cheapest gain first — the order with the least tax. Nothing is sold
              and nothing is recommended. This is the figure, so the decision is yours to make
              with it in front of you.
            </p>
            <div className="landingProofCard">
              <div className="landingProofLabel">ACME 41.5% → 25%</div>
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
                6.1% of what you move. Two lots cross into long-term treatment in 47 days — waiting
                that long brings it to $3,180.
              </p>
            </div>
            <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>
              Illustrative, showing US treatment; UK Section 104 pooling is handled too. Yours is
              computed from your own purchase history — an estimate, not tax advice.
            </p>
          </div>
        </div>
      </section>

      {/* ── One stock: the read, and what it does to your own book ──
          The driver table itself is in the hero; this is what follows it. */}
      <section id="depth" className="landingSection">
        <h2 className="landingSectionTitle">Ask about a name you own. Get the read, not a verdict.</h2>
        <p className="landingSectionSub">
          What today&apos;s price needs from the drivers the company reports, where the evidence in the
          filings and calls leans, and what it does to the mix you already hold. You write down what you
          believe; Dawo watches the next print.
        </p>
        <div
          style={{
            display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))",
            gap: 24, alignItems: "start", maxWidth: 1180, margin: "24px auto 0",
          }}
        >
          <div>
            <div className="landingChatWrap">
              <div className="landingChatBubbleUser">
                Is NVDA still worth holding after the run-up, or is it priced for perfection?
              </div>
              <div className="landingChatBubbleBot">
                <div style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 6 }}>
                  The read
                </div>
                <div>
                  Today&apos;s price needs data-center revenue to grow about <strong>+24%</strong> a year against a +40%
                  trend; the last print was +117%. With the rest of the model at trend, no other line can reach the
                  price on its own. The evidence on data center leans higher: 14 claims for, 9 against, from the 10-K
                  and the last two calls.
                </div>
                <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 12, marginTop: 12 }}>
                  Whether that is a hold is yours to say — type what you believe and record it.
                </div>
                <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border-soft)", fontSize: "0.82rem", color: "var(--muted)", display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                  <span><strong>What would change it:</strong> a data-center print below +24%, or gross margin slipping from 75%</span>
                  <span style={{ color: "var(--accent-text)", fontWeight: 600 }}>3 sources</span>
                </div>
              </div>
            </div>
            <div className="landingChatPills">
              <span className="landingChatPill">What does gross margin need to be?</span>
              <span className="landingChatPill">Show me the 14 claims</span>
              <span className="landingChatPill">What if data-center growth halves?</span>
            </div>
          </div>
          <div>
            {/* The half only your own book can answer: not "is this a good
                company" but "is it good for me". Frequently the honest reply
                to "should I buy into AI" is: you already have, three ways. */}
            <div className="landingProofCard">
              <div className="landingProofLabel">You already own this</div>
              <p className="landingProofLead" style={{ marginBottom: 0 }}>
                2.0% of your portfolio is NVDA — all of it through funds you hold rather than the
                share itself.
              </p>
              <p className="landingProofNote">
                $40,000 more here would take global equity to 74%, outside the 5-point band you set in March.
              </p>
            </div>
            <div className="landingProofCard">
              <div className="landingProofLabel">What Dawo watches for you</div>
              <p className="landingProofLead" style={{ marginBottom: 0 }}>
                The next data-center print, and the gross-margin line.
              </p>
              <p className="landingProofNote">
                When either crosses what you wrote down, Today says so. Most mornings it is nothing, and it says that too.
              </p>
            </div>
            <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>
              Illustrative — yours is written from your actual holdings.
            </p>
          </div>
        </div>
      </section>

      {/* ── What else you get: one row of three cards, a figure and a line each.
          These replaced four sections (the risk-desk view, Today, why trust,
          and what paying a percentage buys) that said the same things at
          essay length. */}
      <section id="more" className="landingSection">
        <h2 className="landingSectionTitle">And the rest of the desk.</h2>
        <div className="landingCardRow">
          <div className="landingProofCard">
            <div className="landingProofLabel">Your portfolio, as a risk desk sees it</div>
            <div className="landingFigValue rd-num" style={{ fontSize: "1.6rem" }}>VaR 2.8%</div>
            <p className="landingProofNote">
              Six health scores and four stress scenarios on your actual holdings. Connect a broker read-only or upload a CSV.
            </p>
          </div>
          <div className="landingProofCard">
            <div className="landingProofLabel">Today, only what touched your money</div>
            <div className="landingFigValue rd-num" style={{ fontSize: "1.6rem" }}>1 thesis to review</div>
            <p className="landingProofNote">
              The day&apos;s filings, ratings and moves, read against your names. Most mornings that is a short list.
            </p>
          </div>
          <div className="landingProofCard">
            <div className="landingProofLabel">What paying a percentage buys</div>
            <div className="landingFigValue rd-num" style={{ fontSize: "1.6rem" }}>$3,000–$6,000 a year</div>
            <p className="landingProofNote">
              On a $600k portfolio, for a plan you don&apos;t write and math you don&apos;t see. Dawo is free during beta; you write the plan and it checks the arithmetic.
            </p>
          </div>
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
        <FaqAccordion faqs={FAQS} />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "FAQPage",
              mainEntity: FAQS.map((f) => ({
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
          See what your portfolio looks like under the hood.
        </h2>
        <p className="landingSectionSub" style={{ marginBottom: 22 }}>
          No signup, no credit card — the demo loads a sample portfolio you can poke at.
        </p>
        <div style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
          <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
          <a href="/signup" className="landingHeroSecondary">Create a free account →</a>
        </div>
      </section>
      </main>

      {/* ── Footer ────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterCredential" style={{ marginBottom: 14, fontWeight: 600 }}>
          🏆 Best Project — Product Faculty AI PM Demo Day · judged by OpenAI, Anthropic &amp; Menlo Ventures
        </div>
        <div className="landingFooterLinks">
          <a href="/demo">Demo</a>
          <a href="/read">Reads</a>
          <a href="/ledger">Ledger</a>
          <a href="/methodology">Methodology</a>
          <a href="/blog">Blog</a>
          <a href="/glossary">Glossary</a>
          <a href="/contact">Contact</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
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
