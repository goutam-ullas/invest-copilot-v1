"use client";

import { useEffect, useState } from "react";

// ─── Plan data (extracted from pricing page) ─────────────────────────────────

const PLANS = [
  {
    id: "starter",
    name: "Free",
    monthlyPrice: 0,
    annualPrice: 0,
    badge: null as string | null,
    desc: "Import your portfolio, see what's working and what's not, and chat with Dawo — free forever.",
    cta: "Start for free",
    ctaHref: "/login",
    featured: false,
    isPro: false,
    features: [
      { text: "Unified portfolio (CSV + 1 broker connection)", included: true },
      { text: "Holdings, P&L, sector breakdown", included: true },
      { text: "Concentration flags + risk alerts", included: true },
      { text: "Stock research (3/day — verdict + 3 signals)", included: true },
      { text: "Top 3 daily stock ideas", included: true },
      { text: "AI chat with Dawo (10 messages/day)", included: true },
      { text: "Screener (top 25 results)", included: true },
      { text: "Full portfolio review + actions", included: false },
      { text: "Deep research (forensics, valuation, sentiment)", included: false },
      { text: "Risk analytics + new-money allocator", included: false },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: 19,
    annualPrice: 149,
    annualMonthly: 12,
    badge: "Best value" as string | null,
    desc: "Deep research on every holding. Portfolio reviews, risk analytics, and unlimited AI analysis.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?plan=pro",
    featured: true,
    isPro: false,
    features: [
      { text: "Everything in Free — unlimited", included: true },
      { text: "Unlimited AI chat + stock research", included: true },
      { text: "3 broker connections (unified portfolio)", included: true },
      { text: "Portfolio review + action recommendations", included: true },
      { text: "Deep research: forensics, valuation, sell-side, sentiment", included: true },
      { text: "Active coverage (75 stocks, living thesis)", included: true },
      { text: "Risk analytics (VaR, correlation, factors)", included: true },
      { text: "New-money allocator with impact preview", included: true },
      { text: "Full screener results", included: true },
    ],
  },
  {
    id: "advisor",
    name: "Advisor",
    monthlyPrice: 49,
    annualPrice: 399,
    annualMonthly: 33,
    badge: null as string | null,
    desc: "For independent advisors and power users. Team seats, client portfolios, PDF reports.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?plan=advisor",
    featured: false,
    isPro: false,
    features: [
      { text: "Everything in Pro", included: true },
      { text: "Up to 25 client portfolios", included: true },
      { text: "Up to 3 team seats", included: true },
      { text: "10 broker connections", included: true },
      { text: "200 stock coverage slots", included: true },
      { text: "Client-ready PDF exports", included: true },
      { text: "Priority data refresh (2x faster)", included: true },
      { text: "Batch research (20 stocks at once)", included: true },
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
    a: "Upload your portfolio and see your holdings with sector breakdown and risk flags. Get research on 3 stocks a day, 3 daily stock ideas, and chat with Dawo 10 times a day. Upgrade to Pro for deep research, portfolio reviews, and unlimited access.",
  },
  {
    q: "Can I import my existing portfolio?",
    a: "Yes — connect via Plaid (10,000+ brokers including Fidelity, Vanguard, Schwab), direct Schwab OAuth, or upload a CSV. All your accounts merge into one unified portfolio so Dawo can analyze your full picture.",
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
    q: "What kind of analysis does Dawo run?",
    a: "Forensic quality checks (Beneish, Piotroski), valuation models (DCF, peer comps, FCF yield), risk analytics (VaR, correlation, factor attribution), sell-side consensus, and management sentiment from SEC filings. Over 70 engines run on demand when you ask a question.",
  },
];

// Demo data removed — landing page no longer shows stock-level examples

// ─── Component ───────────────────────────────────────────────────────────────

export function LandingPage() {
  const [annual, setAnnual] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  // Scroll to hash section on mount (e.g. arriving from /benchmarks#pricing)
  useEffect(() => {
    const hash = window.location.hash.replace("#", "");
    if (hash) {
      const el = document.getElementById(hash);
      if (el) {
        // Small delay to let the page render before scrolling
        setTimeout(() => el.scrollIntoView({ behavior: "smooth" }), 100);
      }
    }
  }, []);

  return (
    <div className="landing">
      {/* ── Nav ─────────────────────────────────────────────────── */}
      <nav className="landingNav">
        <a href="/" className="landingBrand">
          Dawo
        </a>
        <div className="landingNavLinks">
          <a href="#how" className="landingNavLink">How it works</a>
          <a href="#sample" className="landingNavLink">Analysis</a>
          <a href="/benchmarks" className="landingNavLink">Benchmarks</a>
          <a href="#pricing" className="landingNavLink">Pricing</a>
          <a href="#faq" className="landingNavLink">FAQ</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/login" className="landingNavCta">Get started</a>
        </div>
      </nav>

      {/* ── Hero ────────────────────────────────────────────────── */}
      <section id="hero" className="landingSection landingHero">
        <h1 className="landingH1">
          Your portfolio, <span style={{ color: "var(--accent)" }}>deeply analyzed.</span><br />
          Not just tracked.
        </h1>
        <p className="landingSub">
          Valuation, scenario analysis, risk modeling, quality signals — Dawo researches your holdings and the broader market to find what matters. No expertise needed, results explained clearly.
        </p>
        <div className="landingCtas">
          <a href="/login" className="landingCtaPrimary">Get started — it's free</a>
          <a href="/login" className="landingCtaSecondary">Sign in</a>
        </div>
        {/* Stats bar */}
        <div className="landingStats">
          <div className="landingStat">70+ analytical engines</div>
          <div className="landingStatDot" />
          <div className="landingStat">Institutional-grade analysis</div>
          <div className="landingStatDot" />
          <div className="landingStat">50+ signals per stock</div>
          <div className="landingStatDot" />
          <div className="landingStat">Free to start</div>
        </div>
      </section>

      {/* ── How it works ────────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">How it works</h2>
        <div className="landingSteps">
          {[
            {
              icon: "1",
              title: "Connect your portfolio",
              desc: "CSV or broker link. Dawo sees your full picture: holdings, sectors, concentration, and risk.",
            },
            {
              icon: "2",
              title: "Ask anything about your holdings",
              desc: "\"Is NVDA overweight?\" \"Run forensics on my tech stocks.\" \"What happens in a downturn?\" Dawo runs the analysis, not just a search.",
            },
            {
              icon: "3",
              title: "Get answers, not opinions",
              desc: "Forensic flags, valuation models, risk metrics, peer comparisons. Computed on your data, explained clearly. You decide.",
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
        <h2 className="landingSectionTitle">What Dawo finds in your portfolio</h2>
        <p className="landingSectionSub">
          Most tools show you positions and P&L. Dawo shows what they mean — and what to consider doing about it.
        </p>

        {/* 3 intelligence cards */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16, maxWidth: 900, margin: "0 auto" }}>
          <div className="landingSampleCard" style={{ borderLeft: "3px solid var(--tone-caution)" }}>
            <div className="landingSampleLabel">Hidden concentration</div>
            <p style={{ fontSize: "0.88rem", lineHeight: 1.6, color: "var(--text)", margin: "8px 0" }}>
              Is 30% of your portfolio in one stock? Dawo detects concentration risk, sector overexposure, and false diversification — automatically.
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
              What happens to your portfolio if the market drops 30%? Dawo stress-tests your holdings with VaR, correlation analysis, and downside scenarios.
            </p>
          </div>
        </div>

        <div style={{ textAlign: "center", marginTop: 20 }}>
          <a href="/login" style={{ fontSize: "0.88rem", color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}>
            Analyze your portfolio for free →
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
            Annual <span style={{ fontSize: "0.75rem", color: "var(--tone-good)", fontWeight: 600, marginLeft: 4 }}>Save up to 35%</span>
          </span>
        </div>

        {/* Plan cards */}
        <div className="landingPricingGrid">
          {PLANS.map((plan) => (
            <div key={plan.id} className={`pricingCard ${plan.featured ? "pricingCardFeatured" : ""}`}>
              {plan.badge && <div className="pricingFeaturedBadge">{plan.badge}</div>}

              {/* row 1: name */}
              <div className={`pricingPlanName ${plan.featured ? "pricingPlanNameFeatured" : ""}`}>{plan.name}</div>

              {/* row 2: description */}
              <p className="pricingDesc">{plan.desc}</p>

              {/* row 3: price */}
              <div className="pricingPrice">
                {plan.monthlyPrice > 0 ? (
                  <>
                    {annual && "annualMonthly" in plan && (
                      <span style={{ fontSize: "1.4rem", color: "var(--muted)", textDecoration: "line-through", marginRight: 6, alignSelf: "center" }}>
                        ${plan.monthlyPrice}
                      </span>
                    )}
                    <span className="pricingCurrency">$</span>
                    <span className="pricingAmount">{annual && "annualMonthly" in plan ? plan.annualMonthly : plan.monthlyPrice}</span>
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

              {/* row 4: annual line */}
              <div className="pricingPriceAnnual">
                {plan.monthlyPrice > 0 && annual && "annualPrice" in plan && (
                  <>Billed ${plan.annualPrice}/yr · Save {Math.round((1 - plan.annualPrice / (plan.monthlyPrice * 12)) * 100)}%</>
                )}
                {plan.monthlyPrice > 0 && !annual && "annualMonthly" in plan && (
                  <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualMonthly}/mo billed annually</span>
                )}
                {plan.monthlyPrice === 0 && <span>&nbsp;</span>}
              </div>

              {/* row 5: CTA button */}
              <a href={plan.ctaHref} className={`pricingCta ${plan.featured ? "pricingCtaFeatured" : "pricingCtaSecondary"}`}>
                {plan.cta}
              </a>

              {/* row 6: divider */}
              <div className="pricingDivider" />

              {/* row 7: feature list */}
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
      <section className="landingSection" style={{ textAlign: "center", padding: "32px 24px 48px" }}>
        <h2 style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--text)", marginBottom: 12 }}>
          Stop guessing. Start analyzing.
        </h2>
        <p style={{ fontSize: "0.92rem", color: "var(--muted)", marginBottom: 20, maxWidth: 520, margin: "0 auto 20px", lineHeight: 1.6 }}>
          Deep research on every holding you own. Free to start, no credit card.
        </p>
        <div style={{ display: "flex", justifyContent: "center", gap: 12 }}>
          <a href="/login?plan=pro" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "var(--accent)", color: "#fff", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
            Start 14-day free trial
          </a>
          <a href="/login" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "transparent", border: "1px solid rgba(255,255,255,0.1)", color: "var(--text)", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
            or start free
          </a>
        </div>
      </section>

      {/* ── Footer ──────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterLinks">
          <a href="#sample">Analysis</a>
          <a href="/benchmarks">Benchmarks</a>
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
