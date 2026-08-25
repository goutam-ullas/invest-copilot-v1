import { DemoCycler, FaqAccordion, HashScroller, MobileMenuToggle } from "./LandingInteractive";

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

// Three arrivals, three doors. Ordered deliberately: the drifted portfolio is
// the largest group and the one a stranger can get a real answer for in
// twenty seconds without connecting anything. The single-name door is last
// because it is coverage-bound, which is a fact about our data rather than
// about how good that door is.
const DOORS = [
  {
    href: "/diagnose",
    ask: "“My portfolio got concentrated without me deciding it.”",
    does: "Type your biggest few positions. See what you are actually exposed to.",
    free: "20 seconds · nothing to connect",
  },
  {
    href: "/lab",
    ask: "“I hold an index fund, or cash. Where should this go?”",
    does: "Build a mix and watch what it did through 1973, 2008 and 2022.",
    free: "no account · a century of history",
  },
  {
    href: "/demo",
    ask: "“Is this one company worth holding?”",
    does: "The full read on a name — the case for, the case against, and the sources.",
    free: "sample portfolio · no signup",
  },
] as const;

// ─── Static data ────────────────────────────────────────────────────────────
// NOTE: pricing stays hidden during beta — access is not price-gated yet.
// The "free during beta" framing stands in for a plan comparison.

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What does Dawo cost?", a: "Nothing, during beta. Every part of it is free - the research, the strategy lab, the portfolio work, the tax-aware transition path. No credit card, no trial clock, no feature held back for a paid tier. There will be a paid plan eventually, and we haven't settled what sits in it; what we can say is that we're not going to take away something you're already relying on." },
  { q: "Why do I need an account?", a: "So Dawo can remember. The strategy lab works with no account at all - build a mix, test it against a century of history, no sign-up. An account is for the things that have to be kept (a mix, a target, a conviction you wrote down), the things that are yours (the transition path works out routes from the lots you actually hold), and one thing that has to reach you: we email you when something you decided comes under pressure. That last one is the only reason we ask for an email address." },
  { q: "Will Dawo tell me what stocks to buy?", a: "No. Dawo doesn't hand you buy/sell signals. It gives you evidence-trailed research views - valuation, scenarios, forensic checks, and a conviction score - on any stock you research and on every holding you own, plus the conditions that would change the call. You decide what to do." },
  { q: "Can I take my research with me?", a: "Yes. Export any verdict as a Markdown or PDF memo with its citations intact, and import your own spreadsheet model so Dawo can reconcile its view against yours and reprice the difference." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic's Claude as the primary reasoning model. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together." },
];

// 2026-06-18 — real tickers on the hero (founder decision). Each card is an
// ILLUSTRATIVE research example: real names so the output reads as genuine, but
// the figures are for demonstration only and are NOT a live call or advice (the
// disclaimer + thesis prefix make this explicit). Run Dawo live for the current
// view on any ticker.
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

// Health tiles carry an inline plain-English gloss in the detail line.
const DEMO_HEALTH_TILES = [
  { label: "Concentration", value: "HHI 1,847", status: "caution" as const, detail: "Top holding is 22% — how lopsided your bets are" },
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

// Illustrative daily brief (the "Today" surface). Real tickers, demonstration
// figures only (matching the hero) — not a live call or advice.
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

// What's-behind-a-verdict explainer — every term shown the way the product shows
// it, paired with a plain-English gloss (the legibility / jargon-translation pillar).
const VERDICT_ANATOMY = [
  ["The verdict + conviction", "A clear call — Undervalued, Fairly valued, or Overvalued — and how strongly the evidence backs it."],
  ["Bear · Base · Bull", "The price under a pessimistic, expected, and optimistic case. 'Now' is today's price; change an assumption and it recomputes."],
  ["A full DCF — and a reverse one", "A discounted-cash-flow valuation, plus a reverse-DCF that back-solves the growth the market is already pricing in."],
  ["Valuation, cross-checked", "Fwd P/E, EV/EBITDA, FCF yield — never read alone, always against peers and analyst consensus."],
  ["Forensic accounting checks", "Beneish (earnings-manipulation), Piotroski (accounting quality), and Altman Z (bankruptcy risk) — screened on every filing."],
  ["The bull and bear case, argued", "Both sides of the thesis are pressure-tested before the call — so you see what would prove it wrong."],
  ["Wall Street, side by side", "The sell-side consensus and price targets, next to Dawo's own view — so you can agree or disagree."],
];

// vs-ChatGPT contrast rows: [general chatbot, Dawo].
const COMPARE_ROWS = [
  ["Answers from training data", "Pulls live SEC filings and market data on every run"],
  ["A plausible paragraph", "A verdict, a conviction level, and a fair-value range"],
  ["No accounting checks", "Beneish, Piotroski, Altman run every time"],
  ["Can't tell you if it was right", "Scores every call against the outcome — methodology public"],
  ["You can't open the math", "Every number traces to a dated source"],
];

// ─── Helpers ─────────────────────────────────────────────────────────────────

const statusColor = (s: "good" | "caution" | "concern") =>
  s === "good" ? "var(--tone-good)" : s === "caution" ? "var(--tone-warn)" : "var(--tone-bad)";
const statusLabel = (s: "good" | "caution" | "concern") =>
  s === "good" ? "Good" : s === "caution" ? "Caution" : "Concern";
const vsSpColor = (v: string) =>
  v === "Better" ? "var(--tone-good)" : v === "Worse" ? "var(--tone-bad)" : "var(--muted)";

// Static, no-network render of the "Today" morning brief — the hero artifact.
// `compact` (hero use) drops the "What changed" block for vertical balance and
// fits the brief into the hero's right column. Token-only; illustrative data.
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
        <span className="rd-display" style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)" }}>Your morning brief</span>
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

// ─── Server Component ───────────────────────────────────────────────────────

export function LandingPage() {
  return (
    <div className="landing">
      <HashScroller />

      {/* ── Nav ─────────────────────────────────────────────────── */}
      <nav className="landingNav">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <a href="/" className="landingBrand">
            Dawo
          </a>
          <span
            style={{
              fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.08em",
              textTransform: "uppercase", color: "var(--accent-text, #1A8FD4)",
              border: "1px solid var(--accent-border, rgba(26,143,212,0.4))", borderRadius: 4,
              padding: "1px 5px", lineHeight: 1.4,
            }}
            title="Dawo is in beta — features and coverage are still evolving."
          >
            Beta
          </span>
        </span>
        <div className="landingNavLinks">
          <a href="#how" className="landingNavLink">How it works</a>
          <a href="#depth" className="landingNavLink">What&apos;s behind a verdict</a>
          <a href="/methodology" className="landingNavLink">Methodology</a>
          <a href="/blog" className="landingNavLink">Blog</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/contact" className="landingNavGhost">Get in touch</a>
          <a href={PRICING_V2 ? "/lab" : "/demo"} className="landingNavCta">
            {PRICING_V2 ? "Open the lab" : "See it live"}
          </a>
        </div>
        <MobileMenuToggle />
      </nav>

      <main>
      {/* ── Hero: action-oriented copy + the real research card as the artifact ── */}
      <section className="landingSection landingHero">
        <div className="landingHeroGrid">
          <div className="landingHeroCopy">
            <h1 className="landingH1">
              {PRICING_V2 ? (
                <>Decide what you believe about your money — and <span style={{ color: "var(--accent)" }}>keep the receipt</span></>
              ) : (
                <>Make sharper investment decisions with <span style={{ color: "var(--accent)" }}>institutional-grade research</span></>
              )}
            </h1>
            <p className="landingSub">
              {PRICING_V2 ? (
                <>
                  Dawo does the institutional work — valuation, accounting red flags, the
                  downside — then hands the decision back to you, writes down why you made
                  it, and tells you when the facts change. Start with whichever of these is
                  actually your question.
                </>
              ) : (
                <>
                  You&apos;ve got RSUs, a few high-conviction bets, and a nagging sense you&apos;re missing what a real
                  analyst would catch. Dawo does the institutional work — valuation, accounting red flags, the
                  downside — on everything you own or research, in plain English. You still make the call.
                </>
              )}
            </p>
            {/* The front door.
                Under pricing v2 the primary CTA is the lab, not the demo. The
                lab is genuinely open — the backend serves it with no user at
                all — so this is the shortest path from arriving to learning
                something true, and it asks for nothing. The demo stays as the
                second link rather than being retired outright: it is currently
                the best-converting asset here, and replacing it should be a
                measured decision rather than an assumed one. */}
            {PRICING_V2 ? (
              <>
                <div className="landingDoors">
                  {DOORS.map((d) => (
                    <a key={d.href} href={d.href} className="landingDoor">
                      <span className="landingDoorAsk">{d.ask}</span>
                      <span className="landingDoorDo">{d.does}</span>
                      <span className="landingDoorFree">{d.free}</span>
                    </a>
                  ))}
                </div>
                <p className="landingDoorsFoot">
                  All three work without an account. <a href="/demo">Or explore a sample portfolio →</a>
                </p>
              </>
            ) : (
              <div className="landingCtas">
                <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
                <a href="/signup" className="landingHeroSecondary">or create a free account →</a>
              </div>
            )}
            <p style={{ marginTop: 14, fontSize: "0.78rem", color: "var(--muted)" }}>
              {PRICING_V2
                ? "Everything free during beta · An account is for keeping your work and telling you when the facts change · Read-only broker access · Not financial advice"
                : "Free during beta · Read-only broker access · Not financial advice"}
            </p>
          </div>
          <div className="landingHeroArtifact">
            <div style={{ borderRadius: 14, overflow: "hidden", border: "1px solid var(--border-soft)", boxShadow: "var(--elev-2)", lineHeight: 0 }}>
              <img
                src="/dawo-hero.png"
                alt="Dawo's Today view — a portfolio brief with the day's market and your book, the thesis to revisit, and Dawo's analysis."
                style={{ width: "100%", height: "auto", display: "block" }}
              />
            </div>
            <p className="landingHeroArtifactCaption">
              A quick tour of the live product. Illustrative — not a recommendation.
            </p>
          </div>
        </div>
      </section>

      {/* ── How it works ──────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">
          {PRICING_V2 ? "What you actually do here" : "How it works"}
        </h2>
        <div className="landingSteps">
          {(PRICING_V2 ? [
            { icon: "1", title: "See it plainly", desc: "What you hold, or what this company is. Valuation, accounting checks, the downside — facts before opinions, with a source for every number." },
            { icon: "2", title: "Decide, and say why", desc: "Dawo does not pick for you. You commit — hold, add, trim, exit — and write the because in your own words. That sentence is the thing that lasts." },
            { icon: "3", title: "Say what would change your mind", desc: "Name the trigger while you are calm: a margin, a growth rate, a rating. Dawo watches it, so the next decision is not made in a panic." },
            { icon: "4", title: "Find out whether you were right", desc: "When the trigger fires you decide again — against your own earlier words. Over a year that becomes a record of how you actually think, which nothing else can reconstruct." },
          ] : [
            { icon: "1", title: "Start with a ticker or your portfolio", desc: "Research any stock by symbol, or connect your brokerage (read-only) or upload a CSV to bring in everything you own." },
            { icon: "2", title: "Dawo runs its research pipeline", desc: "Live filings and market data feed a valuation, peer comps, forensic accounting checks, and a scenario stress test — plus a portfolio-level risk scan." },
            { icon: "3", title: "You get a verdict you can interrogate", desc: "A clear call with a conviction score, the conditions that would flip it, and a source for every number. Follow up in plain English." },
          ]).map((step) => (
            <div key={step.icon} className="landingStep">
              <div className="landingStepIcon">{step.icon}</div>
              <div className="landingStepTitle">{step.title}</div>
              <div className="landingStepDesc">{step.desc}</div>
            </div>
          ))}
        </div>
        <p
          style={{
            maxWidth: 760, margin: "32px auto 0", textAlign: "center",
            fontSize: "0.9rem", color: "var(--text-2)", lineHeight: 1.6,
          }}
        >
          <strong style={{ color: "var(--text)" }}>Who it&apos;s for:</strong> self-directed investors who pick
          their own stocks, hold for months or years, and want the analysis behind a verdict — not day
          traders, options speculators, or index-only investors.
        </p>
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
          </div>
        </div>
        <div style={{ maxWidth: 720, margin: "28px auto 0", display: "grid", gap: 10 }}>
          {VERDICT_ANATOMY.map(([term, gloss]) => (
            <div
              key={term}
              style={{
                display: "flex", gap: 14, alignItems: "baseline", flexWrap: "wrap",
                background: "var(--card)", border: "1px solid var(--border-soft)",
                borderRadius: 10, padding: "12px 16px",
              }}
            >
              <strong style={{ color: "var(--text)", fontSize: "0.9rem", minWidth: 150 }}>{term}</strong>
              <span className="landingTermGloss" style={{ fontSize: "0.86rem", flex: 1, minWidth: 200, lineHeight: 1.5 }}>{gloss}</span>
            </div>
          ))}
        </div>
        <p className="landingDemoDisclaimer">
          Every term is shown the way Dawo shows it. Illustrative figures here — not a live call or advice. Run Dawo live on any ticker.
        </p>
      </section>

      {/* ── Two peers: your portfolio (risk-desk view) + your morning brief ── */}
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
          {/* Right — your morning brief (peer title + image, matching the left) */}
          <div>
            <h2 className="landingColTitle">Your morning brief, written for you.</h2>
            <p className="landingColSub">
              Every morning Dawo reads your holdings and the day&apos;s filings, ratings, and moves — then writes
              what changed, what it means, and which theses to revisit.
            </p>
            <BriefMock brief={DEMO_BRIEF} />
            <p className="landingDemoDisclaimer" style={{ textAlign: "left" }}>Illustrative brief — yours is written from your actual holdings.</p>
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

      {/* ── vs ChatGPT ────────────────────────────────────────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Isn&apos;t this just ChatGPT for stocks?</h2>
        <p className="landingSectionSub">No. A general model summarizes what it read. Dawo runs the analysis.</p>
        <div className="landingCompare">
          <div className="landingCompareCol">
            <div className="landingCompareHead">A general chatbot</div>
            {COMPARE_ROWS.map((r) => <div key={r[0]} className="landingCompareRow">{r[0]}</div>)}
          </div>
          <div className="landingCompareCol landingCompareColB">
            <div className="landingCompareHead">Dawo</div>
            {COMPARE_ROWS.map((r) => <div key={r[1]} className="landingCompareRow">{r[1]}</div>)}
          </div>
        </div>
        <p className="landingDemoDisclaimer">The difference between a friend who reads the news and an analyst who runs the numbers.</p>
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
          {PRICING_V2 ? "Start with a mix, or with what you own." : "See what your portfolio looks like under the hood."}
        </h2>
        <p className="landingSectionSub" style={{ marginBottom: 22 }}>
          {PRICING_V2
            ? "The lab needs no account at all. The sample portfolio shows the rest of it."
            : "No signup, no credit card — the demo loads a sample portfolio you can poke at."}
        </p>
        <div style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
          {PRICING_V2 ? (
            <>
              <a href="/lab" className="landingCtaPrimary">Open the lab — no signup</a>
              <a href="/demo" className="landingHeroSecondary">or explore a sample portfolio →</a>
            </>
          ) : (
            <>
              <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
              <a href="/signup" className="landingHeroSecondary">Create a free account →</a>
            </>
          )}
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
