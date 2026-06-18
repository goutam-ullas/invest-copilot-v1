import { DemoCycler, FaqAccordion, HashScroller, MobileMenuToggle } from "./LandingInteractive";

// ─── Static data ────────────────────────────────────────────────────────────
// NOTE: pricing stays hidden during beta — access is not price-gated yet.
// The "free during beta" framing stands in for a plan comparison.

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What will Dawo cost after beta?", a: "Dawo is free during beta - no credit card. After beta, the core product stays free (the Starter tier), and Pro will be $19/mo for unlimited research, full analytical depth, and portfolio risk analytics. There's no surprise paywall on what you're already using today." },
  { q: "Will Dawo tell me what stocks to buy?", a: "No. Dawo doesn't hand you buy/sell signals. It gives you evidence-trailed research views - valuation, scenarios, forensic checks, and a conviction score - on any stock you research and on every holding you own, plus the conditions that would change the call. You decide what to do." },
  { q: "Do I have to go digging for insights?", a: "No. Dawo writes you a daily brief on your portfolio - what changed across your holdings, what it means, and which theses are worth a second look - waiting the moment you open the Today tab, with a weekly version by email. You can still ask anything on demand, but the daily read comes to you." },
  { q: "Can I take my research with me?", a: "Yes. Export any verdict as a Markdown or PDF memo with its citations intact, and import your own spreadsheet model so Dawo can reconcile its view against yours and reprice the difference." },
  { q: "What kind of analysis does Dawo run?", a: "Earnings quality and accounting checks (Beneish, Piotroski, Altman Z), valuation models (cash flow, peer comparisons, growth expectations), risk analytics (downside risk, correlation, volatility), Wall Street analyst consensus, and management sentiment from SEC filings. Each stock gets a scenario-anchored research view with the conditions that hold or change it." },
  { q: "How accurate is Dawo's analysis?", a: "Dawo publishes scenario-anchored research, not predictions - and it measures itself. Every verdict is recorded with its conviction and target, then scored against what the stock actually did at 3, 6, and 12 months, using hit thresholds we publish. We're in beta, so the track record is still building; the live numbers and full methodology are on the methodology page. Our targets are conditional on assumptions you can see and disagree with." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic's Claude as the primary reasoning model. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together." },
  { q: "How is Dawo different from asking ChatGPT or Perplexity about stocks?", a: "A general model summarizes what it read in training data - it doesn't run real analysis or measure itself. Dawo pulls live SEC filings, runs valuation models, performs forensic accounting checks, and scores its own track record against outcomes. You get a verdict, a conviction score, and an evidence trail you can open - not a plausible-sounding paragraph. It's the difference between a friend who reads the news and an analyst who runs the numbers." },
  { q: "How is Dawo different from Koyfin, Seeking Alpha, or Morningstar?", a: "Those give you data terminals and article libraries - you still do the analysis, or read someone else's take. Dawo runs the analysis for you: it pulls the filings, builds the valuation, checks the accounting, and hands you a verdict with a conviction score and an evidence trail - then scores its own calls against what the stock actually did. It's a research analyst working your portfolio, not a screen full of numbers or a feed of opinions." },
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
  ["Piotroski 8/9", "Accounting-quality score; 9 is pristine."],
  ["Beneish: Pass", "Screens for signs of earnings manipulation."],
  ["Altman Z: Safe", "Bankruptcy-risk score; higher is safer."],
  ["Valuation, cross-checked", "Fwd P/E, EV/EBITDA, FCF yield — never read alone, always against peers and analyst consensus."],
];

const SCREEN_EXAMPLES = [
  "GARP: EPS growth ≥ 15%, PEG < 1.5, mkt cap > $5B",
  "large-cap quality value, P/E under 18",
  "dividend stocks with yield above 3%",
  "high-growth tech, EPS growth ≥ 20%",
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
        width: "100%", maxWidth: compact ? 440 : 600, margin: compact ? "0" : "22px auto 0",
        background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 14,
        padding: "16px 18px", boxShadow: "var(--elev-1)",
      }}
    >
      {/* Dated Today header — mirrors the real Today surface chrome (title + date) */}
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: 12 }}>
        <span style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)" }}>Your morning brief</span>
        <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>Tue, Jun 15</span>
      </div>
      {/* Pulse verdict + Dawo's authored headline */}
      <div style={{ display: "flex", alignItems: "center", gap: 7, marginBottom: 8 }}>
        <span style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--tone-warn)", display: "inline-block" }} />
        <span style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--tone-warn)" }}>{brief.pulse}</span>
      </div>
      <div style={{ fontSize: "1.02rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4, marginBottom: 14 }}>{brief.headline}</div>
      {/* Facts: market + your book */}
      <div style={{ display: "grid", gap: 6, paddingBottom: 14, marginBottom: 14, borderBottom: "1px solid var(--border-soft)" }}>
        <div style={{ fontSize: "0.82rem", color: "var(--text-2)" }}><span style={{ color: "var(--muted)" }}>The market · </span>{brief.market}</div>
        <div style={{ fontSize: "0.82rem", color: "var(--text-2)" }}><span style={{ color: "var(--muted)" }}>Your book · </span>{brief.book}</div>
      </div>
      {/* Dawo's analysis */}
      <div style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 8 }}>Dawo&apos;s analysis</div>
      <p style={{ fontSize: "0.9rem", color: "var(--text)", lineHeight: 1.55, margin: "0 0 12px" }}>{brief.analysis}</p>
      {brief.notes.map(([sym, body]) => (
        <p key={sym} style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 8px" }}>
          <strong style={{ color: "var(--text)" }}>{sym} </strong>{body}
        </p>
      ))}
      {/* What changed — full variant only */}
      {!compact && (
        <>
          <div style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", margin: "14px 0 8px" }}>What changed today</div>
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
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/demo" className="landingNavCta">See it live</a>
        </div>
        <MobileMenuToggle />
      </nav>

      <main>
      {/* ── Hero: action-oriented copy + the real research card as the artifact ── */}
      <section className="landingSection landingHero">
        <div className="landingHeroGrid">
          <div className="landingHeroCopy">
            <h1 className="landingH1">
              Make sharp investment decisions with <span style={{ color: "var(--accent)" }}>institutional-grade research</span>
            </h1>
            <p className="landingSub">
              The same research Wall Street runs — DCF valuations, accounting checks, stress tests,
              sell-side consensus — done for you in seconds and explained in plain English. Every
              verdict traces back to SEC filings, earnings data, analyst ratings, price action,
              technical signals and more — not opinions. Ask follow-ups, dig deeper, and get clear,
              sourced analysis you can build on.
            </p>
            {/* Who this is for — pre-qualifies the right reader; the wrong
                audience self-selects out without burning trial conversion. */}
            <p style={{ marginTop: 2, fontSize: "0.85rem", color: "var(--text-2)", lineHeight: 1.5 }}>
              For self-directed investors who pick their own stocks, hold for months or years,
              and want to read the work — not be told what to buy.
            </p>
            <div className="landingCtas">
              <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
              <a href="/signup" className="landingHeroSecondary">or create a free account →</a>
            </div>
            <p style={{ marginTop: 14, fontSize: "0.78rem", color: "var(--muted)" }}>
              Free during beta · then Pro $19/mo, free tier stays · Read-only broker access · Not financial advice
            </p>
            {/* AI-PM credential, surfaced above the fold (also kept in the footer). */}
            <p style={{ marginTop: 10, fontSize: "0.74rem", color: "var(--muted)", fontStyle: "italic" }}>
              🏆 Best Project — Product Faculty AI PM Demo Day, judged by product leaders from OpenAI, Anthropic &amp; Menlo Ventures.
            </p>
          </div>
          <div className="landingHeroArtifact">
            <BriefMock brief={DEMO_BRIEF} compact />
            <p className="landingHeroArtifactCaption">
              Your morning brief — written from your holdings and the day&apos;s filings, ratings, and moves.
              Illustrative; yours runs on your actual portfolio. Not a live call or advice.
            </p>
          </div>
        </div>
      </section>

      {/* ── How it works ──────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">How it works</h2>
        <div className="landingSteps">
          {[
            { icon: "1", title: "Start with a ticker or your portfolio", desc: "Research any stock by symbol, or connect your brokerage (read-only) or upload a CSV to bring in everything you own." },
            { icon: "2", title: "Dawo runs its research pipeline", desc: "Live filings and market data feed a valuation, peer comps, forensic accounting checks, and a scenario stress test — plus a portfolio-level risk scan." },
            { icon: "3", title: "You get a verdict you can interrogate", desc: "A clear call with a conviction score, the conditions that would flip it, and a source for every number. Follow up in plain English." },
          ].map((step) => (
            <div key={step.icon} className="landingStep">
              <div className="landingStepIcon">{step.icon}</div>
              <div className="landingStepTitle">{step.title}</div>
              <div className="landingStepDesc">{step.desc}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── Single-stock research (the verdict-first proof artifact) ── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Researching one stock? See the whole picture in one run.</h2>
        <p className="landingSectionSub">
          Point Dawo at any ticker and get the verdict, conviction, a fair-value range, the accounting
          checks, and Wall Street&apos;s consensus — side by side, in plain English.
        </p>
        <div style={{ marginTop: 22 }}>
          <DemoCycler stocks={DEMO_STOCKS} />
        </div>
        <p className="landingDemoDisclaimer">
          Illustrative figures for demonstration — not a live call or advice. Run Dawo live on any ticker.
        </p>
      </section>

      {/* ── Depth: what's behind a verdict (legibility + jargon translation) ── */}
      <section id="depth" className="landingSection">
        <h2 className="landingSectionTitle">What actually happens behind a verdict</h2>
        <p className="landingSectionSub">
          Most AI gives you a paragraph. Dawo gives you a research file — every step visible, every term in plain English.
        </p>
        <div style={{ maxWidth: 720, margin: "22px auto 0", display: "grid", gap: 10 }}>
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
          Every figure traces to a dated SEC filing or market feed. Nothing here is a guess dressed up as a fact.
        </p>

        {/* Screening — Dawo researches the whole market, not just what you own. */}
        <div style={{ marginTop: 48 }}>
          <h3 className="landingSectionTitle" style={{ fontSize: "1.4rem" }}>Not sure what to research? Screen in plain English.</h3>
          <p className="landingSectionSub">Describe what you&apos;re looking for; Dawo maps it to factor scores, valuation, and consensus — and every match is one click from a full research view.</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "center", marginTop: 14 }}>
            {SCREEN_EXAMPLES.map((q) => (
              <span
                key={q}
                style={{
                  fontSize: "0.78rem", color: "var(--muted)", background: "var(--bg-inset)",
                  border: "1px solid var(--border, rgba(255,255,255,0.10))",
                  borderRadius: 16, padding: "6px 13px", whiteSpace: "nowrap",
                }}
              >
                {q}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* ── Portfolio use case (clearly separated) ──────────────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Already invested? See your portfolio the way a risk desk would.</h2>
        <p className="landingSectionSub">
          Connect your brokerage read-only, or upload a CSV. Dawo merges every account into one view,
          scores six health dimensions, and stress-tests it against real market scenarios.
        </p>
        <div style={{ maxWidth: 760, margin: "22px auto 0" }}>
          <div className="landingHealthGrid">
            {DEMO_HEALTH_TILES.map((tile) => (
              <div key={tile.label} className="landingHealthTile">
                <div className="landingHealthTileLabel">{tile.label}</div>
                <div className="landingHealthTileValue">{tile.value}</div>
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
                  <td style={{ color: "var(--tone-bad)", fontWeight: 600 }}>{row.impact}</td>
                  <td style={{ color: "var(--tone-bad)" }}>{row.loss}</td>
                  <td style={{ color: vsSpColor(row.vsSp), fontWeight: 500 }}>{row.vsSp}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="landingDemoDisclaimer">Illustrative $50k portfolio. Your analysis runs on your actual holdings with live data.</p>
        </div>
      </section>

      {/* ── Conversational / agentic flow (research-framed) ─────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Ask in plain English. Get a plan, the work, and a conclusion.</h2>
        <p className="landingSectionSub">
          Complex questions get a visible plan, step-by-step execution against live data, and a structured
          answer with next steps. Either way, every number comes from a real tool run you can open — not a
          plausible-sounding paragraph.
        </p>
        <div className="landingChatWrap">
          <div className="landingChatBubbleUser">
            My portfolio feels too concentrated. Walk me through the risk and suggest how to spread it out.
          </div>
          <div className="landingChatBubbleBot">
            <div style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 6 }}>
              Plan · 4 of 4 done
            </div>
            <ul style={{ margin: "0 0 14px", padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 4 }}>
              <li><span style={{ color: "var(--tone-good)" }}>✓</span> Mapped concentration — single-stock + sector</li>
              <li><span style={{ color: "var(--tone-good)" }}>✓</span> Pulled factor tilts — growth, value, quality</li>
              <li><span style={{ color: "var(--tone-good)" }}>✓</span> Stress-tested the top risks — 2008, COVID, rate shock</li>
              <li><span style={{ color: "var(--tone-good)" }}>✓</span> Found the gaps → screened quality candidates to fill them</li>
            </ul>
            <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 12 }}>
              <strong>Bottom line:</strong> Your portfolio is essentially one bet — large-cap tech. Your top
              holding is ~34%, about 7× a typical single-name weight, so a tech drawdown would hit you roughly
              twice as hard as the S&amp;P.
            </div>
            <div style={{ marginTop: 12 }}>
              <strong>Worth considering:</strong> trimming the top name toward ~15%, and adding sectors you
              don&apos;t hold (healthcare, staples) to cut single-sector risk. Here&apos;s the math behind each →
            </div>
            <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border-soft)", fontSize: "0.82rem", color: "var(--muted)", display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
              <span><strong>Watch next:</strong> next tech earnings (mid-July) · CPI release</span>
              <span style={{ color: "var(--accent-text)", fontWeight: 600 }}>3 sources</span>
            </div>
          </div>
        </div>
        <div className="landingChatPills">
          <span className="landingChatPill">Show the rebalance math</span>
          <span className="landingChatPill">Compare my top holding to its closest peers</span>
          <span className="landingChatPill">What if rates spike instead?</span>
          <span className="landingChatPill">Deep-dive my top holding</span>
        </div>
        <p className="landingDemoDisclaimer">Suggestions are research, not personalized advice. You decide what to do.</p>
      </section>

      {/* ── Who Dawo is for (behavior-based; self-directed individuals) ── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Who Dawo is for</h2>
        <p className="landingSectionSub">
          Self-directed investors who want analyst-grade rigor without a Bloomberg subscription. If you
          pick your own stocks, hold for months or years, and want to understand the analysis behind a
          verdict — not just be told what to buy — Dawo fits how you already work.
        </p>
        <p
          className="landingTermGloss"
          style={{ maxWidth: 560, margin: "12px auto 0", textAlign: "center", fontSize: "0.86rem", lineHeight: 1.55 }}
        >
          Not built for: day traders, options speculators, signal-followers, or index-only investors.
          Dawo doesn&apos;t pick stocks for you — it shows you the work so you can.
        </p>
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
          See what your portfolio looks like under the hood.
        </h2>
        <p className="landingSectionSub" style={{ marginBottom: 22 }}>No signup, no credit card — the demo loads a sample portfolio you can poke at.</p>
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
