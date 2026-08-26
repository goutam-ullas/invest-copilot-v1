import { DemoCycler, FaqAccordion, HashScroller } from "./LandingInteractive";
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

const DEMO_STOCKS = [
  {
    name: "Apple Inc.", ticker: "AAPL", price: "$232.40",
    verdict: "Undervalued", verdictColor: "good" as const, conviction: 68, convictionLabel: "High",
    thesis: "Illustrative example (figures for demonstration, not a live call). Probability-weighted expected price implies meaningful upside vs current; an installed-base + services flywheel underpins multi-year visibility, with clean forensics (Piotroski 8/9) and durable margins. Key risk: hardware-cycle dependence.",
    signals: [
      { label: "Revenue trend", value: "Accelerating", positive: true },
      { label: "Profitability", value: "Expanding", positive: true },
      { label: "Balance sheet", value: "Fortress", positive: true },
      { label: "Guidance", value: "Beat & raised", positive: true },
      { label: "Momentum", value: "Positive", positive: true },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "8/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "29.4x" }, { label: "EV/EBITDA", value: "23.1x" }, { label: "FCF Yield", value: "3.3%" }, { label: "Div Yield", value: "0.5%" }],
    targets: { bear: "$205", base: "$268", bull: "$315" },
  },
  {
    name: "Microsoft Corp.", ticker: "MSFT", price: "$478.20",
    verdict: "Fairly valued", verdictColor: "warn" as const, conviction: 41, convictionLabel: "Low",
    thesis: "Illustrative example (figures for demonstration, not a live call). Scenario base case roughly matches current price; quality is intact (Piotroski 7/9, clean Beneish) but the multiple already prices the AI-cloud ramp. Key risks: capex digestion and decel in the cloud growth rate.",
    signals: [
      { label: "Revenue trend", value: "Slow growth", positive: null as boolean | null },
      { label: "Profitability", value: "Strong margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "In-line", positive: null as boolean | null },
      { label: "Momentum", value: "Neutral", positive: null as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "7/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "32.6x" }, { label: "EV/EBITDA", value: "23.8x" }, { label: "FCF Yield", value: "2.7%" }, { label: "Div Yield", value: "0.7%" }],
    targets: { bear: "$415", base: "$490", bull: "$570" },
  },
  {
    name: "NVIDIA Corp.", ticker: "NVDA", price: "$171.30",
    verdict: "Richly valued", verdictColor: "bad" as const, conviction: 72, convictionLabel: "High",
    thesis: "Illustrative example (figures for demonstration, not a live call). Trades well above the sector median as the datacenter ramp matures; multiple-compression risk if growth decelerates faster than consensus. Piotroski 7/9 quality is strong but priced for perfection. Key risk: hyperscaler capex digestion.",
    signals: [
      { label: "Revenue trend", value: "Decelerating", positive: null as boolean | null },
      { label: "Profitability", value: "Elite margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "Softening", positive: false as boolean | null },
      { label: "Momentum", value: "Stretched", positive: false as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "7/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "44.2x" }, { label: "EV/EBITDA", value: "38.6x" }, { label: "FCF Yield", value: "1.9%" }, { label: "Div Yield", value: "0.02%" }],
    targets: { bear: "$120", base: "$155", bull: "$205" },
  },
];

const DEMO_HEALTH_TILES = [
  { label: "Concentration", value: "HHI 1,847", status: "caution" as const, detail: "22% on your statement — 41% counting unvested grants and fund overlap" },
  { label: "Sector coverage", value: "8 / 11 sectors", status: "caution" as const, detail: "Missing energy, utilities, materials" },
  { label: "Valuation", value: "P/E 24.3", status: "good" as const, detail: "In line with the S&P 500" },
  { label: "Beta", value: "1.12x", status: "good" as const, detail: "Moves a bit more than the market" },
  { label: "Quality", value: "ROE 28.4%", status: "good" as const, detail: "Well above the 15% bar" },
  { label: "Risk", value: "VaR 2.8%", status: "good" as const, detail: "Your typical worst day, 95% of the time" },
];

const DEMO_STRESS_ROWS = [
  { scenario: "Market crash", impact: "-26.4%", loss: "-$13,200", vsSp: "Better" },
  { scenario: "Tech crash", impact: "-31.2%", loss: "-$15,600", vsSp: "Worse" },
  { scenario: "Rate spike", impact: "-8.1%", loss: "-$4,050", vsSp: "Better" },
  { scenario: "Recession", impact: "-18.7%", loss: "-$9,350", vsSp: "Similar" },
];

// ─── The "plan half" demo data ───────────────────────────────────────────────
// One illustrative $420k portfolio runs through all three sections below, so
// the numbers stay consistent when a reader adds them up: a 41.5% all-in stake
// in ACME (§1), a mix to move it toward (§2), and what that move costs (§3).
// Every figure is demonstration-only and each section says so beneath the card.
const DEMO_EXPOSURE = [
  { label: "Broker shows", value: "22.0%", tone: null as string | null },
  { label: "With unvested", value: "38.4%", tone: "var(--tone-warn)" },
  { label: "Through your funds", value: "3.1%", tone: null as string | null },
  { label: "All in", value: "41.5%", tone: "var(--tone-warn)" },
];

const DEMO_MIX = [
  { label: "Global equity", pct: 68 },
  { label: "Government bonds", pct: 14 },
  { label: "Gold", pct: 10 },
  { label: "Cash", pct: 8 },
];

const DEMO_MIX_OUTCOMES = [
  { label: "Per year", value: "+7.2%", tone: null as string | null },
  { label: "Deepest fall", value: "−31%", tone: "var(--tone-bad)" },
  { label: "Back to even", value: "4.5 yrs", tone: null as string | null },
  { label: "In 2022", value: "−11%", tone: "var(--tone-bad)" },
];

const DEMO_TAX = [
  { label: "You would sell", value: "$69,000", tone: null as string | null },
  { label: "Realised gain", value: "$20,700", tone: null as string | null },
  { label: "Estimated tax", value: "$4,140", tone: "var(--tone-warn)" },
  { label: "All in", value: "$4,210", tone: "var(--tone-warn)" },
];

const DEMO_BRIEF = {
  pulse: "Needs a look",
  headline: "Your tech tilt is doing the work — but it's a concentrated bet.",
  market: "S&P 500 +0.4% · Nasdaq −0.2% · Energy leading, Tech lagging",
  book: "AAPL +3.1% · NVDA −2.4% · 1 thesis to review",
  analysis: "Risk appetite is back and your largest names are riding it — but the book is essentially one bet on large-cap tech, so a sector wobble would hit you harder than the index.",
  notes: [
    ["AAPL", "Earnings beat validates the demand thesis; durability, not direction, is the real debate."],
    ["NVDA", "Priced for perfection at ~2× the sector median — multiple compression is the risk."],
  ],
  changed: [
    ["AAPL", "Earnings beat & raised guidance"],
    ["NVDA", "Downgraded to Hold at a major bank"],
  ],
};

function BriefMock({ brief, compact = false }: { brief: typeof DEMO_BRIEF; compact?: boolean }) {
  return (
    <div
      style={{
        width: "100%", maxWidth: compact ? 440 : 600, margin: 0,
        background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 14,
        padding: "16px 18px", boxShadow: "var(--elev-1)",
      }}
    >
      {/* Dated Today header — mirrors the real Today surface chrome (title + date) */}
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 12 }}>
        <span className="rd-display" style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)" }}>Today</span>
        <span className="rd-num" style={{ fontSize: "0.74rem", color: "var(--muted)" }}>Tue, Jun 15</span>
      </div>
      {/* Pulse verdict + Dawo's authored headline */}
      <div style={{ display: "flex", alignItems: "center", gap: 7, marginBottom: 8 }}>
        <span style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--tone-warn)", display: "inline-block" }} />
        <span className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--tone-warn)" }}>{brief.pulse}</span>
      </div>
      <div className="rd-display" style={{ fontSize: "1.02rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4, marginBottom: 14 }}>{brief.headline}</div>
      {/* Facts: market + your book */}
      <div style={{ display: "grid", gap: 6, paddingBottom: 14, marginBottom: 14, borderBottom: "1px solid var(--border-soft)" }}>
        <div style={{ fontSize: "0.82rem", color: "var(--text-2)" }}><span style={{ color: "var(--muted)" }}>The market · </span>{brief.market}</div>
        <div style={{ fontSize: "0.82rem", color: "var(--text-2)" }}><span style={{ color: "var(--muted)" }}>Your book · </span>{brief.book}</div>
      </div>
      {/* Dawo's analysis */}
      <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 8 }}>Dawo&apos;s analysis</div>
      <p style={{ fontSize: "0.9rem", color: "var(--text)", lineHeight: 1.55, margin: "0 0 12px" }}>{brief.analysis}</p>
      {brief.notes.map(([sym, body]) => (
        <p key={sym} style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 8px" }}>
          <strong style={{ color: "var(--text)" }}>{sym} </strong>{body}
        </p>
      ))}
      {/* What changed — full variant only */}
      {!compact && (
        <>
          <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", margin: "14px 0 8px" }}>What changed today</div>
          {brief.changed.map(([sym, body]) => (
            <div key={sym} style={{ display: "flex", gap: 8, alignItems: "baseline", marginBottom: 5 }}>
              <span style={{ fontSize: "0.8rem", fontWeight: 700, color: "var(--accent-text)", minWidth: 46 }}>{sym}</span>
              <span style={{ fontSize: "0.82rem", color: "var(--text-2)" }}>{body}</span>
            </div>
          ))}
        </>
      )}
    </div>
  );
}



// ─── Static data ────────────────────────────────────────────────────────────
// NOTE: pricing stays hidden during beta — access is not price-gated yet.
// The "free during beta" framing stands in for a plan comparison.

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What does Dawo cost?", a: "Nothing, during beta. Every part of it is free - the research, the strategy lab, the portfolio work, the tax-aware transition path. No credit card, no trial clock, no feature held back for a paid tier. There will be a paid plan eventually, and we haven't settled what sits in it; what we can say is that we're not going to take away something you're already relying on." },
  { q: "Why do I need an account?", a: "So Dawo can save your work. The strategy lab and the portfolio check both run without one. An account stores the things that are yours - a saved mix, a target allocation, a decision you recorded - and lets Dawo work from your actual holdings. The email address is used to notify you when something you decided to watch actually changes." },
  { q: "Will Dawo tell me what stocks to buy?", a: "No. Dawo doesn't hand you buy/sell signals. It gives you evidence-trailed research views - valuation, scenarios, forensic checks, and a conviction score - on any stock you research and on every holding you own, plus the conditions that would change the call. You decide what to do." },
  { q: "Can I take my research with me?", a: "Yes. Export any verdict as a Markdown or PDF memo with its citations intact, and import your own spreadsheet model so Dawo can reconcile its view against yours and reprice the difference." },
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
const ADVISER_ROWS: [string, string, string][] = [
  ["Cost on a $600k portfolio", "0.5–1% a year — $3,000 to $6,000", "Free during beta"],
  ["The plan", "Written for you", "You write it — Dawo supplies the evidence and checks the arithmetic"],
  ["Tax on the move", "Rule of thumb, reviewed quarterly", "Lot by lot, before you act"],
  ["“What about this name I heard about?”", "Usually deflected", "Two-sided read, plus what it does to your mix"],
  ["Whether your own calls have been any good", "Not typically shown", "Kept, and shown back to you"],
];

// Substantiation for the fee range above. 2026 State of Financial Planning
// Fees (Datos Insights for Envestnet | MoneyGuide, n=491 advisers): the
// bundled AUM fee averages 0.96%, down from 1.05%.
const FEE_SOURCE = {
  text: "Advice is usually charged as a percentage of what you own. The 2026 State of Financial Planning Fees study puts the average bundled AUM fee at 0.96%; flat-fee and lower-cost models exist too.",
  href: "https://resources.envestnet.com/whitepapers/2026-state-of-financial-planning-fees",
  label: "2026 State of Financial Planning Fees",
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

const statusColor = (s: "good" | "caution" | "concern") =>
  s === "good" ? "var(--tone-good)" : s === "caution" ? "var(--tone-warn)" : "var(--tone-bad)";
const statusLabel = (s: "good" | "caution" | "concern") =>
  s === "good" ? "Good" : s === "caution" ? "Caution" : "Concern";
const vsSpColor = (v: string) =>
  v === "Better" ? "var(--tone-good)" : v === "Worse" ? "var(--tone-bad)" : "var(--muted)";

// A row of labelled figures inside a proof card. `tone` is a semantic token
// (warn/bad), never a raw colour, so both themes stay legible.
function FigRow({ figs }: { figs: { label: string; value: string; tone: string | null }[] }) {
  return (
    <div className="landingFigs">
      {figs.map((f) => (
        <div key={f.label}>
          <div className="landingFigLabel">{f.label}</div>
          <div className="landingFigValue rd-num" style={f.tone ? { color: f.tone } : undefined}>{f.value}</div>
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
      {/* ── Hero: action-oriented copy + the real research card as the artifact ── */}
      {/* One line, one way in. The page used to open with a screenshot, a
          three-card chooser and a four-step explainer before anyone could do
          anything; all of that was describing the product to people who had
          come to use it. */}
      <section className="landingSection landingHero">
        <div className="landingHeroLean">
          {/* Hero says what Dawo does; the subline does the recognising.
              This reader already knows the portfolio is a mess — that is not
              the news. That it is fixable without paying a percentage is.

              Subline paragraph 2 is the table of contents for the three
              sections below it: what you own (#exposure), what it should be
              and what the move costs (#plan). Keep those in the same order —
              if the sections are reordered, reorder the promise with them. */}
          <h1 className="landingH1 landingH1Lean">
            Make sharper investment decisions — with research and a plan you can{" "}
            <span style={{ color: "var(--accent)" }}>check line by line</span>.
          </h1>
          {/* Name real holdings, not categories of holding. An earlier draft
              read "a job, a few convictions, and whatever you did with the
              rest" — each item one level above the actual thing, so the
              reader had to translate before recognising themselves.
              "Shares from work" stays concrete while covering RSUs, ESPP,
              options and plain grants, so widening the audience does not
              cost the specificity. */}
          <p className="landingSub landingSubLean">
            Your portfolio wasn&apos;t designed. It accumulated — shares from work, a
            few names you picked, an index fund because you were supposed&nbsp;to. Each
            made sense on its own; together they were never a plan.
          </p>
          <p className="landingSub landingSubLean">
            Dawo shows you what you actually own, helps you decide what it should be,
            and prices the way there. Work that usually costs a percentage of everything
            you own, every year — or never gets done at all.
          </p>
          <div className="landingCtas">
            <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
            <a href="/signup" className="landingHeroSecondary">or create a free account →</a>
          </div>
          <p style={{ marginTop: 14, fontSize: "0.78rem", color: "var(--muted)" }}>
            {PRICING_V2
              ? "Free during beta · Read-only broker access · Not financial advice"
              : "Free during beta · Read-only broker access · Not financial advice"}
          </p>
        </div>
      </section>

      {/* ── True exposure: the thing a broker statement cannot tell you ──
          Leads the page because it is the one number that makes this reader
          act, and because no statement they already have shows it. */}
      <section id="exposure" className="landingSection">
        <h2 className="landingSectionTitle">Your broker is understating your biggest bet.</h2>
        <p className="landingSectionSub">
          It reports what has vested. It cannot see what is still vesting, and it does not
          look inside your index fund.
        </p>
        <div style={{ maxWidth: 760, margin: "24px auto 0" }}>
          <div className="landingProofCard">
            <div className="landingProofLabel">Your largest position</div>
            <p className="landingProofLead">
              Your broker shows 22% in ACME. Unvested grants take it to 38%. Your funds hold another 3.1%.
            </p>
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
        <div
          style={{
            display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))",
            gap: 28, alignItems: "start", maxWidth: 1180, margin: "0 auto",
          }}
        >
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
            <h2 className="landingColTitle">The reason you haven&apos;t fixed it is the tax. Here&apos;s the number.</h2>
            <p className="landingColSub">
              Lot by lot, cheapest gain first — which is the tax-minimising order. Nothing is sold
              and nothing is recommended. This is the figure, so you can decide whether it&apos;s
              worth it.
            </p>
            <div className="landingProofCard">
              <div className="landingProofLabel">ACME 41.5% → 25%</div>
              <FigRow figs={DEMO_TAX} />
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

      {/* ── One stock, end to end (the card + its plain-English legend) ── */}
      <section id="depth" className="landingSection">
        <h2 className="landingSectionTitle">One stock, end to end — then ask anything.</h2>
        <p className="landingSectionSub">
          Point Dawo at any ticker for the full read — verdict, conviction, a fair-value range, accounting
          checks, and Wall Street&apos;s consensus. Then ask follow-ups in plain English and get a plan, the
          work, and a conclusion — every number from a real tool run you can open.
        </p>
        <div
          style={{
            display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))",
            gap: 24, alignItems: "start", maxWidth: 1180, margin: "24px auto 0",
          }}
        >
          {/* Left — the full single-stock research card */}
          <div>
            <DemoCycler stocks={DEMO_STOCKS} />
          </div>
          {/* Right — ask Dawo anything about it (label-free; the section title already says "then ask anything") */}
          <div>
            <div className="landingChatWrap">
              <div className="landingChatBubbleUser">
                Is NVDA still worth holding after the run-up, or is it priced for perfection?
              </div>
              <div className="landingChatBubbleBot">
                <div style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 6 }}>
                  Plan · 3 of 3 done
                </div>
                <ul style={{ margin: "0 0 14px", padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 4 }}>
                  <li><span style={{ color: "var(--tone-good)" }}>✓</span> Pulled the latest filing + guidance</li>
                  <li><span style={{ color: "var(--tone-good)" }}>✓</span> Built a DCF and back-solved the market&apos;s implied growth</li>
                  <li><span style={{ color: "var(--tone-good)" }}>✓</span> Checked valuation vs peers and stress-tested the bear case</li>
                </ul>
                <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 12 }}>
                  <strong>Bottom line:</strong> The price already bakes in growth above consensus. The quality holds
                  up — clean forensics, expanding margins — but you&apos;re paying a premium that needs the datacenter
                  ramp to keep compounding. Worth holding if you believe the ramp; the multiple is the risk, not the
                  business.
                </div>
                <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border-soft)", fontSize: "0.82rem", color: "var(--muted)", display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                  <span><strong>What would change it:</strong> a guidance cut, or datacenter growth halving</span>
                  <span style={{ color: "var(--accent-text)", fontWeight: 600 }}>3 sources</span>
                </div>
              </div>
            </div>
            <div className="landingChatPills">
              <span className="landingChatPill">Show the reverse-DCF math</span>
              <span className="landingChatPill">Compare NVDA to AMD and AVGO</span>
              <span className="landingChatPill">What if datacenter growth halves?</span>
            </div>
            {/* The half only your own book can answer: not "is this a good
                company" but "is it good for me". Frequently the honest reply
                to "should I buy into AI" is: you already have, three ways. */}
            <div className="landingProofCard" style={{ marginTop: 18 }}>
              <div className="landingProofLabel">You already own this</div>
              <p className="landingProofLead" style={{ marginBottom: 0 }}>
                2.0% of your portfolio is NVDA — all of it through funds you hold rather than the
                share itself.
              </p>
              <p className="landingProofNote">
                Buying $40,000 more takes global equity to 74%, outside the 5-point band you set in March.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* ── Two peers: your portfolio (risk-desk view) + Today ── */}
      <section className="landingSection">
        <div
          style={{
            display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))",
            gap: 28, alignItems: "start", maxWidth: 1180, margin: "0 auto",
          }}
        >
          {/* Left — portfolio health + stress (the risk-desk view) */}
          <div>
          <h2 className="landingColTitle">Already invested? See your portfolio the way a risk desk would.</h2>
          <p className="landingColSub">
            Connect your brokerage read-only or upload a CSV. Dawo scores six health dimensions and
            stress-tests your holdings against real market scenarios.
          </p>
          <div className="landingHealthGrid">
            {DEMO_HEALTH_TILES.map((tile) => (
              <div key={tile.label} className="landingHealthTile">
                <div className="landingHealthTileLabel">{tile.label}</div>
                <div className="landingHealthTileValue rd-num">{tile.value}</div>
                <div className="landingHealthTileStatus" style={{ color: statusColor(tile.status) }}>{statusLabel(tile.status)}</div>
                <div className="landingHealthTileDetail">{tile.detail}</div>
              </div>
            ))}
          </div>
          <table className="landingStressTable">
            <thead>
              <tr><th>Scenario</th><th>Impact</th><th>Dollar loss</th><th>vs S&amp;P</th></tr>
            </thead>
            <tbody>
              {DEMO_STRESS_ROWS.map((row) => (
                <tr key={row.scenario}>
                  <td style={{ fontWeight: 500 }}>{row.scenario}</td>
                  <td className="rd-num" style={{ color: "var(--tone-bad)", fontWeight: 600 }}>{row.impact}</td>
                  <td className="rd-num" style={{ color: "var(--tone-bad)" }}>{row.loss}</td>
                  <td style={{ color: vsSpColor(row.vsSp), fontWeight: 500 }}>{row.vsSp}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>Illustrative $50k portfolio. Your analysis runs on your actual holdings with live data.</p>
          </div>
          {/* Right — Today (peer title + image, matching the left) */}
          <div>
            <h2 className="landingColTitle">Today: the one thing worth reading about your money.</h2>
            <p className="landingColSub">
              Dawo reads the day&apos;s filings, ratings and moves against your holdings, and tells you what
              actually touched your money. Most mornings that is a short list. Some mornings it is nothing,
              and it says so.
            </p>
            <BriefMock brief={DEMO_BRIEF} />
            <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>Illustrative — yours is written from your actual holdings.</p>
          </div>
        </div>
      </section>

      {/* ── Trust / differentiation (self-measurement-led, condensed) ── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Why trust a verdict from Dawo?</h2>
        <div className="landingTrustHero">
          <div className="landingTrustHeroTitle">We keep score — out loud.</div>
          <p className="landingTrustHeroBody">
            Dawo records every verdict and measures it against what the stock actually did at 3, 6, and 12
            months, using thresholds we publish. We&apos;re in beta, so the track record is still building — but
            the methodology is public and the live numbers are one click away. A general chatbot can&apos;t show
            you this, because it never kept score.
          </p>
          <a href="/methodology" className="landingCtaPrimary" style={{ fontSize: "0.85rem", padding: "9px 18px" }}>See our methodology →</a>
        </div>
        <div className="landingTrustGrid" style={{ marginTop: 8 }}>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></div>
            <strong>Every claim is sourced.</strong>
            <span>Filings, analyst consensus, earnings calls, and forensic signals sit next to the verdict — each dated and traceable.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></div>
            <strong>Read-only by design.</strong>
            <span>Connect your broker to analyze it. Dawo can see balances and positions — it can never place a trade or move money.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg></div>
            <strong>Never used to train AI.</strong>
            <span>Your portfolio is used only to produce your analysis — we require the same of every model provider, including Anthropic&apos;s Claude. No ads, no data sales.</span>
          </div>
        </div>
      </section>

      {/* ── vs paying a percentage of everything you own ─────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">What paying a percentage actually buys.</h2>
        <p className="landingSectionSub">
          A slice of everything you own, every year — for a plan you don&apos;t write and math you
          don&apos;t see.
        </p>
        <div className="landingAdviserWrap">
          <table className="landingAdviser">
            <thead>
              <tr><th /><th>Advice charged on assets</th><th>Dawo</th></tr>
            </thead>
            <tbody>
              {ADVISER_ROWS.map(([what, adviser, dawo]) => (
                <tr key={what}>
                  <td>{what}</td>
                  <td>{adviser}</td>
                  <td>{dawo}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="landingDemoDisclaimer">
          {FEE_SOURCE.text}{" "}
          <a href={FEE_SOURCE.href} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>
            {FEE_SOURCE.label}
          </a>
          .
        </p>
        <p className="landingDemoDisclaimer">
          Dawo is not a financial adviser, has no discretion over your portfolio, and executes
          nothing. It is research, not advice.
        </p>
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
      <section className="landingSection" style={{ textAlign: "center", padding: "32px 24px 48px" }}>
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
          <span>Feedback shapes the roadmap.</span>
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
