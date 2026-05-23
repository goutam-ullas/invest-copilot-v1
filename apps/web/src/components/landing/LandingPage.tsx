import { DemoCycler, FaqAccordion, PricingSection, HashScroller, MobileMenuToggle } from "./LandingInteractive";

// ─── Static data ────────────────────────────────────────────────────────────

const PLANS = [
  {
    id: "starter", name: "Starter", monthlyPrice: 0, annualPrice: 0,
    badge: null as string | null,
    desc: "Track your portfolio, chat with Dawo, and pay $5 per analysis only when you want a deep research run.",
    cta: "Beta access", ctaHref: "/login", featured: false, comingSoon: false,
    features: [
      { text: "Unified portfolio (CSV + broker sync)", included: true, group: "Track your portfolio" },
      { text: "Holdings, P&L, sector breakdown", included: true },
      { text: "Performance charts with benchmarks", included: true },
      { text: "Concentration alerts", included: true },
      { text: "Risk analytics & stress tests", included: true, group: "Analyze your portfolio" },
      { text: "Top 3 daily stock ideas", included: true, group: "Research stocks" },
      { text: "Deep research - $5 per analysis (pay-as-you-go)", included: true },
      { text: "Chat with Dawo", included: true, group: "Ask Dawo" },
      { text: "Included monthly analyses", included: false, group: "Upgrade to unlock" },
      { text: "Action recommendations & portfolio review", included: false },
      { text: "Tax intelligence + trade simulator", included: false },
    ],
  },
  {
    id: "pro", name: "Pro", monthlyPrice: 19, annualPrice: 149, annualMonthly: 12,
    badge: "Best value" as string | null,
    desc: "20 deep analyses included every month - plus portfolio review, tax intelligence, and unlimited Dawo tools.",
    cta: "Beta access", ctaHref: "/login?plan=pro", featured: true, comingSoon: false,
    features: [
      { text: "Everything in Starter", included: true, group: "Track your portfolio" },
      { text: "ETF X-Ray (see-through holdings)", included: true },
      { text: "Portfolio review + action recommendations", included: true, group: "Analyze your portfolio" },
      { text: "Performance attribution", included: true },
      { text: "20 deep analyses included per month", included: true, group: "Research stocks" },
      { text: "Extra analyses: $5 each from wallet", included: true },
      { text: "Forensics, valuation, sell-side, sentiment", included: true },
      { text: "Living thesis on every holding", included: true },
      { text: "Trade simulator + screener", included: true, group: "Take action" },
      { text: "New-money allocator", included: true },
      { text: "Tax intelligence", included: true },
      { text: "Unlimited AI chat", included: true, group: "Ask Dawo" },
    ],
  },
  {
    id: "advisor", name: "Advisor", monthlyPrice: 0, annualPrice: 0,
    badge: "Coming soon" as string | null,
    desc: "For financial advisors managing client portfolios. Multi-account support, team seats, and client-ready reports.",
    cta: "Join the waitlist", ctaHref: "/contact?reason=waitlist", featured: false, comingSoon: true,
    features: [
      { text: "Everything in Pro", included: true },
      { text: "Manage up to 25 client portfolios", included: true },
      { text: "Client names, labels, and notes per account", included: true },
      { text: "Up to 10 broker connections", included: true },
      { text: "Deep coverage on 200+ stocks", included: true },
      { text: "Up to 3 team seats", included: true },
      { text: "Client-ready PDF reports", included: true },
      { text: "Batch research (20 stocks at once)", included: true },
    ],
  },
];

const FAQS = [
  { q: "Is the free trial really free?", a: "Yes. The Pro trial runs for 30 days with full access - no credit card required. We'll remind you before it ends." },
  { q: "What can I do on the Starter plan?", a: "Track your full portfolio with holdings, P&L, sectors, performance charts, and risk analytics - all free. When you want a deep research run on a specific stock, you pay $5 per analysis from your Dawo wallet. Wallet balances never expire and you can top up any amount. Upgrade to Pro for 20 included analyses per month plus portfolio review, tax intelligence, and action recommendations." },
  { q: "How does pay-per-use pricing work?", a: "Every Dawo user has a USD wallet. On-demand deep analyses cost $5 each and are debited from your wallet when you trigger them. Pro subscribers get 20 analyses included per month - these are consumed before your wallet is charged. You can top up any amount from $5 to $500 at a time, and balances never expire. Everything else - portfolio tracking, chat, stress tests, cached research - is unmetered." },
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "Will Dawo tell me what stocks to buy?", a: "Dawo doesn't hand you buy/sell signals. It gives you evidence-trailed research views - valuation, scenarios, forensic checks, and a conviction score - on any stock you research or screen for, and on every holding you own. It shows the math and the conditions that would change the call. You decide what to do." },
  { q: "Can I cancel anytime?", a: "Absolutely. Cancel from Settings at any time. You keep access until the end of your billing period." },
  { q: "What kind of analysis does Dawo run?", a: "Earnings quality and accounting checks, valuation models (cash flow, peer comparisons, growth expectations), risk analytics (downside risk, correlation, volatility), Wall Street analyst consensus, and management sentiment from SEC filings. Each stock gets a scenario-anchored research view with the conditions that hold or change it." },
  { q: "How accurate is Dawo's analysis?", a: "Dawo publishes scenario-anchored research, not predictions. Every research view passes a battery of automated checks before it reaches you - scenario probabilities must sum to 1.0, DCF assumptions must stay within industry bands, target prices must reconcile with peer multiples and consensus, and forensic scores (Piotroski, Beneish, Altman Z) must be clean. That's 56 validation metrics across 16 academic frameworks, run every time. Markets are noisy; our targets are conditional on specific assumptions you can see and disagree with. We'll publish detailed accuracy track records as our coverage history matures." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic Claude as the primary reasoning model. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together." },
  { q: "Is my portfolio data used to train AI models?", a: "No \u2014 and we contractually require the same of every model provider we use. Your portfolio data is sent only to produce your analysis, encrypted in transit, and isolated per account. We don\u2019t sell data or run ads." },
  { q: "How is Dawo different from asking ChatGPT or Perplexity about stocks?", a: "ChatGPT and Perplexity generate answers from a single language model \u2014 they can summarize what they\u2019ve seen in training data, but they don\u2019t run real analysis. Dawo is different: every query activates a full research stack that pulls live SEC filings, runs valuation models, performs forensic accounting checks, and benchmarks results against peer-reviewed sources. You get a conviction score and an evidence trail, not a plausible-sounding paragraph. Think of it as the difference between asking a friend who reads the news and hiring an analyst who runs the numbers." },
];

// 2026-05-18 — demo stocks reworked from real tickers (NVDA / AAPL / COST)
// to abstract illustrative companies. Real-ticker examples on a public
// marketing surface read as security-specific stock-picking content
// under the Adviser Act; abstract examples preserve the visual layout
// of the demo without that exposure. See the pre-launch regulatory plan.
const DEMO_STOCKS = [
  {
    name: "Acme Industries", ticker: "ACME", price: "$182.81",
    verdict: "Undervalued", verdictColor: "good" as const, conviction: 68, convictionLabel: "High",
    thesis: "Illustrative example. Probability-weighted expected price implies meaningful upside vs current. Capex backlog underpins multi-year demand visibility; clean forensics (Piotroski 8/9) and accelerating margins support the thesis. Key risk: customer concentration in top-4 buyers.",
    signals: [
      { label: "Revenue trend", value: "Accelerating", positive: true },
      { label: "Profitability", value: "Expanding", positive: true },
      { label: "Balance sheet", value: "Fortress", positive: true },
      { label: "Guidance", value: "Beat & raised", positive: true },
      { label: "Momentum", value: "Positive", positive: true },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "8/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "32.1x" }, { label: "EV/EBITDA", value: "28.4x" }, { label: "FCF Yield", value: "2.6%" }, { label: "Div Yield", value: "0.04%" }],
    targets: { bear: "$175", base: "$282", bull: "$390" },
  },
  {
    name: "BetaCo Holdings", ticker: "BETA", price: "$255.78",
    verdict: "Fairly valued", verdictColor: "warn" as const, conviction: 37, convictionLabel: "Low",
    thesis: "Illustrative example. Scenario base case roughly matches current price; quality is intact (Piotroski 7/9, clean Beneish) but the multiple is priced for perfection. Key risks: revenue concentration in a single geography and regulatory overhangs.",
    signals: [
      { label: "Revenue trend", value: "Slow growth", positive: null as boolean | null },
      { label: "Profitability", value: "Strong margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "In-line", positive: null as boolean | null },
      { label: "Momentum", value: "Neutral", positive: null as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "7/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "31.8x" }, { label: "EV/EBITDA", value: "24.9x" }, { label: "FCF Yield", value: "3.2%" }, { label: "Div Yield", value: "0.4%" }],
    targets: { bear: "$198", base: "$235", bull: "$285" },
  },
  {
    name: "Gamma Defensives Inc", ticker: "GAMA", price: "$980.85",
    verdict: "Overvalued", verdictColor: "bad" as const, conviction: 75, convictionLabel: "High",
    thesis: "Illustrative example. Trades at ~2x sector median while same-store-sales normalize; multiple compression risk against decelerating growth. Piotroski 6/9 signals solid-but-not-exceptional quality. Recent fee hike already priced in.",
    signals: [
      { label: "Revenue trend", value: "Decelerating", positive: null as boolean | null },
      { label: "Profitability", value: "Stable margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "Soft", positive: false as boolean | null },
      { label: "Momentum", value: "Stretched", positive: false as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "6/9", pass: false }],
    metrics: [{ label: "Fwd P/E", value: "52.8x" }, { label: "EV/EBITDA", value: "37.4x" }, { label: "FCF Yield", value: "1.6%" }, { label: "Div Yield", value: "0.5%" }],
    targets: { bear: "$640", base: "$780", bull: "$1,020" },
  },
];

const DEMO_HEALTH_TILES = [
  { label: "Concentration", value: "HHI: 1,847", status: "caution" as const, detail: "Top holding AAPL is 22%" },
  { label: "Sector coverage", value: "8/11 sectors", status: "caution" as const, detail: "Missing Energy, Utilities, Materials" },
  { label: "Valuation", value: "P/E: 24.3", status: "good" as const, detail: "In line with S&P 500" },
  { label: "Beta", value: "1.12x", status: "good" as const, detail: "Market-like risk" },
  { label: "Quality", value: "ROE: 28.4%", status: "good" as const, detail: "Above 15% threshold" },
  { label: "Risk", value: "VaR: 2.8%", status: "good" as const, detail: "Daily 95% Value at Risk" },
];

const DEMO_STRESS_ROWS = [
  { scenario: "Market crash", impact: "-26.4%", loss: "-$13,200", vsSp: "Better" },
  { scenario: "Tech crash", impact: "-31.2%", loss: "-$15,600", vsSp: "Worse" },
  { scenario: "Rate spike", impact: "-8.1%", loss: "-$4,050", vsSp: "Better" },
  { scenario: "Recession", impact: "-18.7%", loss: "-$9,350", vsSp: "Similar" },
];

// ─── Helper functions ───────────────────────────────────────────────────────

const statusColor = (s: "good" | "caution" | "concern") =>
  s === "good" ? "var(--tone-good)" : s === "caution" ? "var(--tone-warn)" : "var(--tone-bad)";

const statusLabel = (s: "good" | "caution" | "concern") =>
  s === "good" ? "Good" : s === "caution" ? "Caution" : "Concern";

const vsSpColor = (v: string) =>
  v === "Better" ? "var(--tone-good)" : v === "Worse" ? "var(--tone-bad)" : "var(--muted)";

// ─── Server Component ───────────────────────────────────────────────────────

export function LandingPage() {
  return (
    <div className="landing">
      <HashScroller />

      {/* ── Nav ─────────────────────────────────────────────────── */}
      <nav className="landingNav">
        <a href="/" className="landingBrand">Dawo</a>
        <div className="landingNavLinks">
          <a href="#sample" className="landingNavLink">Sample</a>
          <a href="#how" className="landingNavLink">How it works</a>
          <a href="#pricing" className="landingNavLink">Pricing</a>
          <a href="/accuracy" className="landingNavLink">Accuracy</a>
          <a href="#faq" className="landingNavLink">FAQ</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/login" className="landingNavCta">Beta access</a>
        </div>
        <MobileMenuToggle />
      </nav>

      {/* ── Hero ──────────────────────────────────────────────────
          Phase 7.54b — text-only hero (no embedded demo). Compact
          enough that the 2-col Sample section directly underneath
          falls within the first viewport. */}
      <section id="hero" className="landingSection landingHero">
        <h1 className="landingH1">
          Equity research<br />
          <span style={{ color: "var(--accent)" }}>that shows its work.</span>
        </h1>
        <p className="landingSub">
          Valuation, forensic, and scenario checks on any stock - and across your whole portfolio - with the evidence trail behind every call.
        </p>
        <div className="landingCtas">
          <a href="/login" className="landingCtaPrimary">Beta access</a>
          <a href="/demo" className="landingCtaSecondary">Try demo</a>
        </div>
      </section>

      {/* ── Sample (stock + portfolio side-by-side) ──────────────
          Phase 7.54b — restored 2-col layout: LHS cycler (per-stock
          view), RHS health tiles + stress table (portfolio view).
          Moved above "How it works" so the product sits in the
          first viewport without bloating the hero. */}
      <section id="sample" className="landingSection">
        <div className="landingSampleGrid">
          {/* LHS — every stock, fully analyzed */}
          <div className="landingSampleCol">
            <div className="landingSampleColHeader">
              <h2 className="landingSampleColTitle">Every stock, fully analyzed</h2>
              <p className="landingSampleColSub">Pick any ticker. Get a valuation verdict, forensic checks, and a conviction score - grounded in SEC filings.</p>
            </div>
            <DemoCycler stocks={DEMO_STOCKS} />
            <p className="landingDemoDisclaimer">Illustrative examples — not real companies. Run Dawo on any ticker for live output.</p>
          </div>

          {/* RHS — every portfolio, scored across six dimensions */}
          <div className="landingSampleCol">
            <div className="landingSampleColHeader">
              <h2 className="landingSampleColTitle">Every portfolio, scored across six dimensions</h2>
              <p className="landingSampleColSub">Concentration, sector coverage, valuation, volatility, quality, and downside risk - plus stress tests for real scenarios.</p>
            </div>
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
                <tr><th>Scenario</th><th>Impact</th><th>Dollar Loss</th><th>vs S&amp;P</th></tr>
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
        </div>

        {/* Discover — screening + ranked ideas. Dawo isn't only your
            portfolio; it researches and screens the whole market. */}
        <div style={{ marginTop: 56 }}>
          <h3 className="landingSectionTitle" style={{ fontSize: "1.4rem" }}>
            Find ideas, not just track them
          </h3>
          <p className="landingSectionSub">
            Screen the market in plain English, or browse ranked opportunities with the valuation math and evidence behind each one.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "center", marginTop: 14 }}>
            {[
              "GARP: EPS growth ≥ 15%, PEG < 1.5, mkt cap > $5B",
              "large-cap quality value, P/E under 18",
              "dividend stocks with yield above 3%",
              "high-growth tech, EPS growth ≥ 20%",
            ].map((q) => (
              <span
                key={q}
                style={{
                  fontSize: "0.78rem", color: "var(--muted)",
                  background: "rgba(255,255,255,0.04)",
                  border: "1px solid var(--border, rgba(255,255,255,0.10))",
                  borderRadius: 16, padding: "6px 13px", whiteSpace: "nowrap",
                }}
              >
                {q}
              </span>
            ))}
          </div>
          <p className="landingDemoDisclaimer">Plain-English screens map to factor scores, valuation, and consensus — every match is researchable in one click.</p>
        </div>

        {/* Chat preview — Phase 8.1 (2026-05-15). Rewritten to authentically
            showcase the new agentic flow: visible plan, step-by-step
            progress, structured synthesis with action items, and context-
            aware continuation chips. Distinguishes the experience from
            generic chatbots that just generate text. */}
        <div style={{ marginTop: 56 }}>
          <h3 className="landingSectionTitle" style={{ fontSize: "1.4rem" }}>
            Ask anything in plain English
          </h3>
          <p className="landingSectionSub">
            Complex questions get a visible plan, step-by-step execution, and a structured conclusion with action items. Quick lookups stay quick. Either way, every number traces back to real tool runs against live data — not a plausible-sounding paragraph.
          </p>
          <div className="landingChatWrap">
            <div className="landingChatBubbleUser">
              Walk me through what&apos;s wrong with my portfolio. Propose 3 specific rebalancing moves.
            </div>

            <div className="landingChatBubbleBot">
              {/* Plan card — steps with completion checks */}
              <div
                style={{
                  fontSize: "0.62rem",
                  fontWeight: 800,
                  letterSpacing: "0.08em",
                  textTransform: "uppercase",
                  color: "var(--muted)",
                  marginBottom: 6,
                }}
              >
                Plan · 4 of 4 done
              </div>
              <ul
                style={{
                  margin: "0 0 14px",
                  padding: 0,
                  listStyle: "none",
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                }}
              >
                <li><span style={{ color: "var(--tone-good, #4ade80)" }}>✓</span> Mapped concentration — single-stock + sector risk</li>
                <li><span style={{ color: "var(--tone-good, #4ade80)" }}>✓</span> Pulled factor tilts — growth, value, momentum, quality</li>
                <li><span style={{ color: "var(--tone-good, #4ade80)" }}>✓</span> Stress-tested top 3 risks across COVID, GFC, rate shock</li>
                <li><span style={{ color: "var(--tone-good, #4ade80)" }}>✓</span> Surfaced missing sectors → quality candidates</li>
              </ul>

              {/* Bottom line */}
              <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 12 }}>
                <strong>Bottom line:</strong> Your portfolio is fundamentally one bet — tech growth. UBER alone is 34% (7× a typical weight). A market dislocation hits twice as hard as the S&amp;P.
              </div>

              {/* Action items */}
              <div style={{ marginTop: 12 }}>
                <strong>Action items:</strong>
                <ol style={{ margin: "4px 0 0", paddingLeft: 20 }}>
                  <li>Trim UBER 34% → 15%, freeing ~$9.5k</li>
                  <li>Add VHT (healthcare) + KO (staples) at 5% each</li>
                  <li>Keep 5% in AGG to dampen rate-shock drawdown</li>
                </ol>
              </div>

              {/* Watch-next */}
              <div
                style={{
                  marginTop: 12,
                  paddingTop: 10,
                  borderTop: "1px solid var(--border-soft)",
                  fontSize: "0.82rem",
                  color: "var(--muted)",
                }}
              >
                <strong>Watch next:</strong> Q2 tech earnings (mid-July) · CPI release May 14
              </div>
            </div>
          </div>
          <div className="landingChatPills">
            <span className="landingChatPill">Run the rebalance simulation</span>
            <span className="landingChatPill">Compare UBER vs LYFT vs DASH</span>
            <span className="landingChatPill">What if rates spike instead?</span>
            <span className="landingChatPill">Deep dive on UBER</span>
          </div>
        </div>
      </section>

      {/* ── How it works ────────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">How it works</h2>
        <div className="landingSteps">
          {[
            // Phase 7.49 — body copy rewrite. Brand name dropped (#10),
            // pronouns instead. "No prompting required" removed (#11).
            // Step 3 title: "Get answers" → "Answers, not opinions" (#12).
            // "All sourced" preserved as a standalone phrase (#13).
            { icon: "1", title: "Start with any stock, or your portfolio", desc: "Research any ticker, or connect via CSV or broker link to analyze the full picture - holdings, sectors, concentration, and risk." },
            { icon: "2", title: "Get your analysis", desc: "Every holding goes through DCF, peer comps, forensic accounting, and scenario stress tests, plus a portfolio-level risk scan. You get a full health report." },
            { icon: "3", title: "Answers, not opinions", desc: "Every stock has a research view with a conviction score, scenario range, the conditions that flip the view, and forensic checks - each with the evidence trail behind it. Follow up in plain English." },
          ].map((step) => (
            <div key={step.icon} className="landingStep">
              <div className="landingStepIcon">{step.icon}</div>
              <div className="landingStepTitle">{step.title}</div>
              <div className="landingStepDesc">{step.desc}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── Trust Banner ──────────────────────────────────────────
          Phase 7.23n: numbers refreshed against the actual source-of-
          truth (not the .md files, which are stale).
            - 100+ engines: `services/api/app/engines/` has 117 .py
              files; netting infra → ~100 analysis engines.
            - 56 validation metrics: sum of per-benchmark metric checks
              across 16 benchmark categories in `accuracy/page.tsx`.
            - 16 frameworks: named academic/industry models each
              benchmark category implements (Beneish, Piotroski,
              Sloan, Sharpe, Sortino, DCF/Gordon, CAPM, VaR/CVaR,
              HHI, etc.)
            - "Sources cited" — LA verdicts include evidence_ids +
              filing date stamps for every claim. */}
      <section className="landingSection">
        <div className="landingTrustSection">
          <h2 className="landingSectionTitle">Verified by construction</h2>
          <div className="landingTrustStats">
            <div className="landingTrustStat"><div className="landingTrustStatNum">100+</div><div className="landingTrustStatLabel">Analysis engines<br />under the hood</div></div>
            <div className="landingTrustStat"><div className="landingTrustStatNum">56</div><div className="landingTrustStatLabel">Validation checks<br />run on every verdict</div></div>
            <div className="landingTrustStat"><div className="landingTrustStatNum">16</div><div className="landingTrustStatLabel">Academic frameworks<br />Beneish, Piotroski, DCF, CAPM&hellip;</div></div>
            <div className="landingTrustStat"><div className="landingTrustStatNum">SEC</div><div className="landingTrustStatLabel">filings + institutional<br />data on every verdict</div></div>
          </div>
        </div>
      </section>

      {/* ── Pricing (client island) ─────────────────────────────── */}
      <section id="pricing" className="landingSection">
        <h2 className="landingSectionTitle">Pricing</h2>
        <p className="landingSectionSub">Start free. Upgrade when you want deep research on every holding - plus unlimited screening and idea discovery.</p>
        <PricingSection plans={PLANS} />
      </section>

      {/* ── Final CTA ─────────────────────────────────────────────
          Phase 7.49 (#2, #3) — title rewritten to be less salesy;
          collapsed two confusing CTAs ("Start 14-day free trial" +
          "or start free") into one primary `Get started` + secondary
          anchor jump back to the sample. The 14-day Pro trial CTA
          stays in the pricing section where the framing is in context. */}
      <section className="landingSection" style={{ textAlign: "center", padding: "32px 24px 48px" }}>
        <h2 style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--text)", marginBottom: 20 }}>See it on your portfolio.</h2>
        <div style={{ display: "flex", justifyContent: "center", gap: 12 }}>
          <a href="/login" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "var(--accent)", color: "#fff", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>Beta access</a>
          <a href="/demo" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "transparent", border: "1px solid rgba(255,255,255,0.1)", color: "var(--text)", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>Try demo</a>
        </div>
      </section>

      {/* ── Trust & Privacy ────────────────────────────────────────
          Phase 7.49 (#4) — section title rewritten from "Your portfolio,
          your data" (incomplete-sounding) to "What we do with your data".
          (#5) Added "Read-only broker access" as a 6th tile, broken out
          from the previous "Secure by design" bundle so it stands alone. */}
      <section className="landingTrust">
        <h3 className="landingTrustTitle">What we do with your data</h3>
        <div className="landingTrustGrid">
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg></div>
            <strong>We analyze your data. We never train on it.</strong>
            <span>Your portfolio is used only to run your analysis - never to train AI models or improve anyone else&apos;s.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></div>
            <strong>Encrypted end to end</strong>
            <span>Your portfolio data is encrypted in transit and at rest.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg></div>
            <strong>No ads, ever</strong>
            <span>We make money from subscriptions, not from selling your data or showing ads.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></div>
            <strong>Transparent by design</strong>
            <span>Every analysis carries an evidence trail - filings, analyst consensus, earnings calls, forensic signals - visible alongside the verdict.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg></div>
            <strong>Secure by design</strong>
            <span>Enterprise-grade encryption, isolated per-account storage, and routine security audits.</span>
          </div>
          {/* Phase 7.49 (#5) — sixth tile: read-only broker access. */}
          <div className="landingTrustItem">
            <div className="landingTrustIcon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M2 12s3-7 10-7 10 7 10 7"/><path d="M12 5v14"/><path d="M2 12s3 7 10 7 10-7 10-7"/></svg></div>
            <strong>Read-only broker access</strong>
            <span>We can see balances and positions. We can&apos;t place trades or move money - ever.</span>
          </div>
        </div>
      </section>

      {/* ── FAQ (client island) ───────────────────────────────────
          Phase 7.49 (#6) — moved to the last content section before
          the footer. The page's longest read sits at the bottom so
          anyone scrolling past pricing without converting still has
          the answers right there. Trust & Privacy precedes FAQ
          because FAQ links into it ("Is my portfolio data used to
          train AI models?"). */}
      <section id="faq" className="landingSection">
        <h2 className="landingSectionTitle">Frequently asked questions</h2>
        <FaqAccordion faqs={FAQS} />
      </section>

      {/* ── Footer ──────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterLinks">
          <a href="#sample">Sample</a>
          <a href="/accuracy">Accuracy</a>
          <a href="/contact">Contact</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
        </div>
        {/* Social links — add back when profiles are created */}
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
        {/* Phase 7.53 — beta indicator on the marketing footer. */}
        <div className="landingFooterBeta">
          <span className="landingFooterBetaTag">BETA</span>
          <span>Feedback shapes the roadmap.</span>
          <a href="/contact" className="landingFooterBetaLink">Send feedback →</a>
        </div>
        <p className="landingDisclaimer">
          Dawo provides data-driven portfolio analysis for informational and educational purposes only.
          Nothing on this site constitutes investment advice, financial advice, or any form of professional guidance.
          Always conduct your own research and consult a qualified financial advisor before making investment decisions.
          Past performance does not guarantee future results. Investing involves risk, including possible loss of principal.
        </p>
      </footer>
    </div>
  );
}
