"use client";

import { useState } from "react";

// ─── Plan data (extracted from pricing page) ─────────────────────────────────

const PLANS = [
  {
    id: "starter",
    name: "Starter",
    monthlyPrice: 0,
    annualPrice: 0,
    badge: null as string | null,
    desc: "Portfolio insights, basic research, and AI chat with Dawo — free.",
    cta: "Start for free",
    ctaHref: "/login",
    featured: false,
    isPro: false,
    features: [
      { text: "Portfolio upload (CSV + 10,000 brokers)", included: true },
      { text: "Holdings, P&L, sector breakdown", included: true },
      { text: "Concentration flags + risk alerts", included: true },
      { text: "Stock research (5/day — verdict + 3 signals)", included: true },
      { text: "Top 3 daily stock ideas", included: true },
      { text: "AI chat with Dawo (10 messages/day)", included: true },
      { text: "Earnings calendar + 1 daily insight", included: true },
      { text: "Screener (top 25 results)", included: true },
      { text: "2 investment goals", included: true },
      { text: "Full portfolio review + actions", included: false },
      { text: "Deep research (forensics, valuation, sell-side, sentiment)", included: false },
      { text: "New-money allocator", included: false },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: 19,
    annualPrice: 15,
    launchPrice: true,
    originalMonthly: 19,
    badge: "Recommended" as string | null,
    desc: "Full portfolio intelligence — know what needs attention, where money could grow, and which stocks to watch.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?plan=pro",
    featured: true,
    isPro: false,
    features: [
      { text: "Everything in Starter — unlimited", included: true },
      { text: "Portfolio review + action recommendations", included: true },
      { text: "Portfolio X-Ray (ETF overlap, hidden risk)", included: true },
      { text: "New-money allocator with impact preview", included: true },
      { text: "Action queue with broker sync tracking", included: true },
      { text: "All daily insights + market context", included: true },
      { text: "All stock ideas with conviction + rationale", included: true },
      { text: "Deep research: forensics, valuation, sell-side consensus, management sentiment", included: true },
      { text: "Active coverage (75 stocks, living thesis)", included: true },
      { text: "Risk analytics (VaR, correlation, diversification) + factor exposure", included: true },
      { text: "Unlimited AI chat — deep portfolio-aware", included: true },
      { text: "CSV export + 3 broker connections", included: true },
    ],
  },
] as const;

const FAQS = [
  {
    q: "Is the free trial really free?",
    a: "Yes. The Pro trial runs for 14 days with full access — no credit card required. We'll remind you before it ends.",
  },
  {
    q: "What can I do on the free plan?",
    a: "Everything you need to get started: upload your portfolio, see your holdings with sector breakdown and risk flags, get basic research on 5 stocks a day, see 3 daily stock ideas, and chat with Dawo 10 times a day. When you want the full picture — deep research, portfolio review, new-money allocation, and unlimited access — that's Pro.",
  },
  {
    q: "Can I import my existing portfolio?",
    a: "Yes — connect via Plaid (10,000+ brokers including Fidelity, Vanguard, Schwab), direct Schwab OAuth, or upload a CSV.",
  },
  {
    q: "Will Dawo tell me what stocks to buy?",
    a: "Dawo is not a stock-picking tool. It analyzes YOUR portfolio — finds concentration risk, quality issues, and missing sectors. It shows you what to consider with clear tradeoffs. You decide what to do.",
  },
  {
    q: "Can I cancel anytime?",
    a: "Absolutely. Cancel from Settings at any time. You keep access until the end of your billing period.",
  },
  {
    q: "What makes this different from my broker's dashboard?",
    a: "Your broker shows positions and P&L. Dawo shows what those positions mean — concentration risk, sector gaps, quality issues, and what to consider doing. It's the difference between seeing numbers and understanding them.",
  },
];

// ─── Demo data (condensed from demo page) ────────────────────────────────────

const DEMO = {
  symbol: "AAPL",
  name: "Apple Inc.",
  price: 228.44,
  view: "BUY",
  conviction: 72,
  targetBear: 185,
  targetBase: 265,
  targetBull: 320,
  upsidePct: 16.0,
  thesis:
    "Apple's Services segment has reached critical mass, transforming the company from a hardware vendor into a recurring-revenue platform. With 2.35B active devices and Services growing 14% YoY at 74.9% gross margin, each new device sold monetizes a decade-long relationship.",
  whyNow:
    "iPhone 17 cycle (Q3 2026) expected to carry $100–150 ASP premium for AI hardware tier. FY2025 buybacks retired 3.2% of diluted shares.",
  scenarios: [
    { label: "Bear", weight: 25, price: 185, returnPct: -19, color: "var(--tone-bad)" },
    { label: "Base", weight: 55, price: 265, returnPct: 16, color: "var(--accent)" },
    { label: "Bull", weight: 20, price: 320, returnPct: 40, color: "var(--tone-good)" },
  ],
  forensic: {
    beneishM: -3.84,
    beneishLabel: "Clean",
    piotroskiF: 8,
    piotroskiLabel: "Strong",
  },
};

// ─── Component ───────────────────────────────────────────────────────────────

export function LandingPage() {
  const [annual, setAnnual] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  return (
    <div className="landing">
      {/* ── Nav ─────────────────────────────────────────────────── */}
      <nav className="landingNav">
        <a href="/" className="landingBrand">
          Dawo
        </a>
        <div className="landingNavLinks">
          <a href="#how" className="landingNavLink">How it works</a>
          <a href="#sample" className="landingNavLink">Sample</a>
          <a href="#pricing" className="landingNavLink">Pricing</a>
          <a href="#faq" className="landingNavLink">FAQ</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/login" className="landingNavCta">Get started</a>
        </div>
      </nav>

      {/* ── Hero ────────────────────────────────────────────────── */}
      <section id="hero" className="landingSection landingHero">
        <h1 className="landingH1">
          See what your portfolio<br />
          <span style={{ color: "var(--accent)" }}>actually needs.</span>
        </h1>
        <p className="landingSub">
          Import your holdings. Dawo analyzes every position, finds hidden risks, and shows you exactly what to consider — with clear reasoning and tradeoffs.
        </p>
        <div className="landingCtas">
          <a href="/login" className="landingCtaPrimary">Get started — it's free</a>
          <a href="/login" className="landingCtaSecondary">Sign in</a>
        </div>
        {/* Stats bar */}
        <div className="landingStats">
          <div className="landingStat">Every holding analyzed</div>
          <div className="landingStatDot" />
          <div className="landingStat">Professional-grade valuation</div>
          <div className="landingStatDot" />
          <div className="landingStat">Covers what your broker doesn&apos;t</div>
        </div>
      </section>

      {/* ── How it works ────────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">How it works</h2>
        <div className="landingSteps">
          {[
            {
              icon: "1",
              title: "Import your portfolio",
              desc: "CSV or broker connect. Your holdings sync in 30 seconds.",
            },
            {
              icon: "2",
              title: "Get your portfolio diagnosis",
              desc: "Concentration risk, sector gaps, quality flags, and what's working vs what isn't — all explained in plain English.",
            },
            {
              icon: "3",
              title: "See what to consider",
              desc: "Specific actions with tradeoffs: what to trim, what to hold, where new money could go. You decide.",
            },
          ].map((step) => (
            <div key={step.icon} className="landingStep">
              <div className="landingStepIcon">{step.icon}</div>
              <div className="landingStepTitle">{step.title}</div>
              <div className="landingStepDesc">{step.desc}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── Sample report ───────────────────────────────────────── */}
      <section id="sample" className="landingSection">
        <h2 className="landingSectionTitle">What your broker doesn&apos;t tell you</h2>
        <p className="landingSectionSub">
          Your broker shows positions and P&L. Dawo shows what they mean — and what to do about it.
        </p>

        {/* 3 intelligence cards */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16, maxWidth: 900, margin: "0 auto" }}>
          <div className="landingSampleCard" style={{ borderLeft: "3px solid var(--tone-caution)" }}>
            <div className="landingSampleLabel">Hidden concentration</div>
            <p style={{ fontSize: "0.88rem", lineHeight: 1.6, color: "var(--text)", margin: "8px 0" }}>
              Is 30% of your portfolio in one stock? Your broker won&apos;t flag that. Dawo detects concentration risk, sector overexposure, and false diversification.
            </p>
          </div>
          <div className="landingSampleCard" style={{ borderLeft: "3px solid var(--accent)" }}>
            <div className="landingSampleLabel">Quality blind spots</div>
            <p style={{ fontSize: "0.88rem", lineHeight: 1.6, color: "var(--text)", margin: "8px 0" }}>
              Are there better alternatives in the same sector? Dawo runs forensic checks, valuation analysis, and peer comparisons to find what you&apos;re missing.
            </p>
          </div>
          <div className="landingSampleCard" style={{ borderLeft: "3px solid var(--tone-bad)" }}>
            <div className="landingSampleLabel">Real risk exposure</div>
            <p style={{ fontSize: "0.88rem", lineHeight: 1.6, color: "var(--text)", margin: "8px 0" }}>
              What happens to your portfolio if the market drops 30%? Dawo stress-tests your holdings and shows you the risks your broker dashboard hides.
            </p>
          </div>
        </div>

        <div style={{ textAlign: "center", marginTop: 20 }}>
          <a href="/login" style={{ fontSize: "0.88rem", color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}>
            See what Dawo finds in your portfolio →
          </a>
        </div>
      </section>

      {/* ── Pricing ─────────────────────────────────────────────── */}
      <section id="pricing" className="landingSection">
        <h2 className="landingSectionTitle">Simple, transparent pricing</h2>
        <p className="landingSectionSub">Start free. Upgrade when you want full portfolio intelligence — reviews, actions, and deep research on every holding.</p>

        {/* Billing toggle */}
        <div className="landingToggleRow">
          <span style={{ opacity: annual ? 0.55 : 1 }}>Monthly</span>
          <button
            className={`pricingToggle ${annual ? "pricingToggleOn" : ""}`}
            onClick={() => setAnnual(!annual)}
            aria-label="Toggle annual billing"
          >
            <span className={`pricingToggleThumb ${annual ? "pricingToggleThumbOn" : ""}`} />
          </button>
          <span style={{ opacity: annual ? 1 : 0.55 }}>
            Annual <span style={{ fontSize: "0.75rem", color: "var(--tone-good)", fontWeight: 600, marginLeft: 4 }}>20% off</span>
          </span>
        </div>

        {/* Plan cards */}
        <div className="landingPricingGrid">
          {PLANS.map((plan) => (
            <div key={plan.id} className={`pricingCard ${plan.featured ? "pricingCardFeatured" : ""}`}>
              {plan.badge && <div className="pricingFeaturedBadge">{plan.badge}</div>}
              <div className={`pricingPlanName ${plan.featured ? "pricingPlanNameFeatured" : ""}`}>{plan.name}</div>
              <p className="pricingDesc">{plan.desc}</p>

              <div className="pricingPrice">
                {plan.isPro ? (
                  <span className="pricingAmount" style={{ fontSize: "1.6rem" }}>Custom</span>
                ) : plan.monthlyPrice > 0 ? (
                  <>
                    {"launchPrice" in plan && plan.launchPrice && annual && (
                      <span style={{ fontSize: "1.4rem", color: "var(--muted)", textDecoration: "line-through", marginRight: 6, alignSelf: "center" }}>
                        ${plan.originalMonthly}
                      </span>
                    )}
                    <span className="pricingCurrency">$</span>
                    <span className="pricingAmount">{annual ? plan.annualPrice : plan.monthlyPrice}</span>
                    <span className="pricingPeriod">/mo</span>
                  </>
                ) : (
                  <>
                    <span className="pricingCurrency">$</span>
                    <span className="pricingAmount">0</span>
                    <span className="pricingPeriod">/mo</span>
                  </>
                )}
              </div>

              <div className="pricingPriceAnnual">
                {"launchPrice" in plan && plan.launchPrice && annual && <>Billed ${plan.annualPrice * 12}/yr · Launch pricing</>}
                {"launchPrice" in plan && plan.launchPrice && !annual && (
                  <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualPrice}/mo billed annually</span>
                )}
                {plan.isPro && <span style={{ color: "var(--muted)", opacity: 0.7 }}>Tailored to your team</span>}
              </div>

              <a href={plan.ctaHref} className={`pricingCta ${plan.featured ? "pricingCtaFeatured" : "pricingCtaSecondary"}`}>
                {plan.cta}
              </a>

              <div className="pricingDivider" />

              <ul className="pricingFeatureList">
                {plan.features.map((f, i) => (
                  <li key={i} className={`pricingFeatureItem ${f.included ? "" : "dim"}`}>
                    {f.included ? (
                      <span className={`pricingCheck ${plan.featured ? "pricingCheckFeatured" : ""}`}>✓</span>
                    ) : (
                      <span className="pricingDash">–</span>
                    )}
                    {f.text}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      {/* ── FAQ ──────────────────────────────────────────────────── */}
      <section id="faq" className="landingSection">
        <h2 className="landingSectionTitle">Frequently asked questions</h2>
        <div className="landingFaqList">
          {FAQS.map((faq, i) => (
            <button
              key={i}
              className={`landingFaqItem ${openFaq === i ? "landingFaqOpen" : ""}`}
              onClick={() => setOpenFaq(openFaq === i ? null : i)}
            >
              <div className="landingFaqQ">
                <span>{faq.q}</span>
                <span className="landingFaqChevron">{openFaq === i ? "−" : "+"}</span>
              </div>
              {openFaq === i && (
                <div className="landingFaqA">{faq.a}</div>
              )}
            </button>
          ))}
        </div>
      </section>

      {/* ── Final CTA ───────────────────────────────────────────── */}
      <section className="landingSection landingFinalCta">
        <h2 style={{ fontSize: "clamp(1.3rem, 3vw, 1.8rem)", fontWeight: 700, letterSpacing: "-0.02em", marginBottom: 10 }}>
          Your portfolio deserves better than a spreadsheet.
        </h2>
        <p style={{ fontSize: "0.95rem", color: "var(--muted)", marginBottom: 28, lineHeight: 1.6 }}>
          Institutional-grade research on every holding. Free to start, no credit card.
        </p>
        <div className="landingCtas">
          <a href="/login?plan=pro" className="landingCtaPrimary">Start 14-day free trial</a>
          <a href="/login" className="landingCtaSecondary">or start free</a>
        </div>
      </section>

      {/* ── Footer ──────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterLinks">
          <a href="#sample">Sample report</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
        </div>
        <div className="landingFooterCopy">© 2026 Dawo</div>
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
