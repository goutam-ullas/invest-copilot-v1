import { FaqAccordion, HashScroller, MobileMenuToggle } from "./LandingInteractive";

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


// ─── Static data ────────────────────────────────────────────────────────────
// NOTE: pricing stays hidden during beta — access is not price-gated yet.
// The "free during beta" framing stands in for a plan comparison.

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "What does Dawo cost?", a: "Nothing, during beta. Every part of it is free - the research, the strategy lab, the portfolio work, the tax-aware transition path. No credit card, no trial clock, no feature held back for a paid tier. There will be a paid plan eventually, and we haven't settled what sits in it; what we can say is that we're not going to take away something you're already relying on." },
  { q: "Why do I need an account?", a: "So Dawo can save your work. The strategy lab and the portfolio check both run without one. An account stores the things that are yours - a saved mix, a target allocation, a decision you recorded - and lets Dawo work from your actual holdings. The email address is used to notify you when something you decided to watch actually changes." },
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
// Health tiles carry an inline plain-English gloss in the detail line.
// Illustrative daily brief (the "Today" surface). Real tickers, demonstration
// figures only (matching the hero) — not a live call or advice.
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
          <a href="/methodology" className="landingNavLink">Methodology</a>
          <a href="/blog" className="landingNavLink">Blog</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/contact" className="landingNavGhost">Get in touch</a>
          <a href="/demo" className="landingNavCta">See it live</a>
        </div>
        <MobileMenuToggle />
      </nav>

      <main>
      {/* ── Hero: action-oriented copy + the real research card as the artifact ── */}
      {/* One line, one way in. The page used to open with a screenshot, a
          three-card chooser and a four-step explainer before anyone could do
          anything; all of that was describing the product to people who had
          come to use it. */}
      <section className="landingSection landingHero">
        <div className="landingHeroLean">
          <h1 className="landingH1 landingH1Lean">
            Make sharper investment decisions with <span style={{ color: "var(--accent)" }}>data-backed research</span>
          </h1>
          <p className="landingSub landingSubLean">
            Dawo analyses what you own and what you&apos;re considering — valuation,
            accounting checks, the downside — then keeps a record of what you decided
            and tells you when the facts change.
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
