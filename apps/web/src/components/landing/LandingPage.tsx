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
    desc: "See what you actually own. Upload your portfolio and get basic concentration flags — free forever.",
    cta: "Start for free",
    ctaHref: "/login",
    featured: false,
    isPro: false,
    features: [
      { text: "Portfolio upload (CSV + Plaid)", included: true },
      { text: "Holdings view with sector breakdown", included: true },
      { text: "Basic concentration flags", included: true },
      { text: "Daily pulse — portfolio status", included: true },
      { text: "AI chat (5 messages/day)", included: true },
      { text: "Portfolio review + actions", included: false },
      { text: "New-money allocator", included: false },
      { text: "Overlap + hidden concentration detection", included: false },
      { text: "Daily pulse — events + market context", included: false },
    ],
  },
  {
    id: "investor",
    name: "Investor",
    monthlyPrice: 19,
    annualPrice: 15,
    launchPrice: true,
    originalMonthly: 19,
    badge: "Launch offer" as string | null,
    desc: "Full portfolio intelligence — know what needs attention and where new money should go.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?plan=investor",
    featured: true,
    isPro: false,
    features: [
      { text: "Everything in Starter", included: true },
      { text: "Portfolio review with explanations + actions", included: true },
      { text: "New-money allocator with tradeoffs", included: true },
      { text: "Overlap + hidden concentration detection", included: true },
      { text: "Action queue with broker sync", included: true },
      { text: "Full daily pulse (events + market context)", included: true },
      { text: "Investment goals + progress tracking", included: true },
      { text: "Deep research (15 signals, scenarios, forensics)", included: true },
      { text: "Unlimited AI chat — portfolio-aware", included: true },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: -1,
    annualPrice: -1,
    badge: "For teams" as string | null,
    desc: "Unlimited coverage, API access, multi-seat teams, and client portfolios for RIAs.",
    cta: "Contact us",
    ctaHref: "mailto:contact@example.com?subject=Pro%20Plan%20Inquiry",
    featured: false,
    isPro: true,
    features: [
      { text: "Everything in Investor", included: true },
      { text: "Unlimited active coverage", included: true },
      { text: "Multi-seat team access", included: true },
      { text: "Up to 50 client portfolios", included: true },
      { text: "White-label PDF reports", included: true },
      { text: "API access (1,000 calls/day)", included: true },
    ],
  },
] as const;

const FAQS = [
  {
    q: "Is the free trial really free?",
    a: "Yes. The Investor trial runs for 14 days with full access — no credit card required. We'll remind you before it ends.",
  },
  {
    q: "What can I do on the free plan?",
    a: "Upload your portfolio and see what you own — holdings, sectors, concentration flags. You'll see if anything needs attention, but the full review, new-money allocator, and action recommendations require Investor.",
  },
  {
    q: "Can I import my existing portfolio?",
    a: "Yes — connect via Plaid (10,000+ brokers including Fidelity, Vanguard, Schwab), direct Schwab OAuth, or upload a CSV.",
  },
  {
    q: "Will Onyx tell me what stocks to buy?",
    a: "Onyx is not a stock-picking tool. It analyzes your existing portfolio, flags what needs attention, and recommends where new contributions should go — by asset class and sector, not individual stock picks. Deep research on holdings helps you understand what you already own.",
  },
  {
    q: "Can I cancel anytime?",
    a: "Absolutely. Cancel from Settings at any time. You keep access until the end of your billing period.",
  },
  {
    q: "What makes this different from my broker's dashboard?",
    a: "Your broker shows you what you hold. Onyx shows you what your portfolio actually looks like — hidden concentration, overlapping ETFs, false diversification — and tells you what to do about it with clear tradeoffs.",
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
        <a href="/" className="landingBrand">Onyx</a>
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
          Upload your portfolio.<br />
          <span style={{ color: "var(--accent)" }}>See what needs attention.</span>
        </h1>
        <p className="landingSub">
          Onyx analyzes your holdings, shows you what needs attention, and tells you what to do about it — with clear tradeoffs, not black-box advice.
        </p>
        <div className="landingCtas">
          <a href="/login" className="landingCtaPrimary">Upload portfolio</a>
          <a href="/login" className="landingCtaSecondary">Sign in</a>
        </div>
      </section>

      {/* ── How it works ────────────────────────────────────────── */}
      <section id="how" className="landingSection">
        <h2 className="landingSectionTitle">How it works</h2>
        <div className="landingSteps">
          {[
            {
              icon: "1",
              title: "Upload your portfolio",
              desc: "Connect via Plaid (10,000+ brokers), Schwab OAuth, or upload a CSV. Takes 30 seconds.",
            },
            {
              icon: "2",
              title: "AI analyses everything",
              desc: "Deep research on every holding — thesis, scenarios, forensic checks, concentration flags, and overlap detection.",
            },
            {
              icon: "3",
              title: "See what needs attention",
              desc: "Prioritized actions with clear tradeoffs. What to do, what to monitor, and what to leave alone — with explanations.",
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
        <h2 className="landingSectionTitle">Sample research report</h2>
        <p className="landingSectionSub">
          This is what Onyx produces for every holding in your portfolio. Here&apos;s a condensed view for Apple.
        </p>

        <div className="landingSampleWrap">
          {/* Stock header */}
          <div className="landingSampleCard">
            <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "flex-start", justifyContent: "space-between" }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 4 }}>
                  <span style={{ fontSize: "1.4rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{DEMO.name}</span>
                  <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>{DEMO.symbol}</span>
                </div>
                <div style={{ fontSize: "2rem", fontWeight: 700, letterSpacing: "-0.03em", marginBottom: 8 }}>${DEMO.price}</div>
                <span style={{ display: "inline-flex", padding: "5px 18px", borderRadius: 20, background: "rgba(52,199,89,0.18)", border: "1px solid rgba(52,199,89,0.4)", color: "var(--tone-good)", fontSize: "0.95rem", fontWeight: 700, letterSpacing: "0.04em" }}>
                  {DEMO.view}
                </span>
              </div>
              <div style={{ minWidth: 200 }}>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", letterSpacing: "0.08em", textTransform: "uppercase", fontWeight: 600, marginBottom: 6 }}>Conviction</div>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
                    <div style={{ width: `${DEMO.conviction}%`, background: "var(--tone-good)", height: "100%", borderRadius: 6 }} />
                  </div>
                  <span style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--tone-good)" }}>{DEMO.conviction}</span>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginTop: 14 }}>
                  {[
                    { label: "Bear", val: `$${DEMO.targetBear}`, color: "var(--tone-bad)" },
                    { label: "Base", val: `$${DEMO.targetBase}`, color: "var(--accent)" },
                    { label: "Bull", val: `$${DEMO.targetBull}`, color: "var(--tone-good)" },
                  ].map((t) => (
                    <div key={t.label} style={{ textAlign: "center" }}>
                      <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 2 }}>{t.label}</div>
                      <div style={{ fontSize: "0.95rem", fontWeight: 700, color: t.color }}>{t.val}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Thesis */}
          <div className="landingSampleCard">
            <div className="landingSampleLabel">Investment thesis</div>
            <p style={{ fontSize: "0.88rem", lineHeight: 1.65, color: "var(--text)", margin: "0 0 12px" }}>{DEMO.thesis}</p>
            <div style={{ padding: "10px 14px", background: "rgba(10,132,255,0.07)", borderRadius: 8, border: "1px solid rgba(10,132,255,0.18)" }}>
              <div style={{ fontSize: "0.68rem", color: "var(--accent)", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 4 }}>Why now</div>
              <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.55 }}>{DEMO.whyNow}</div>
            </div>
          </div>

          {/* Scenarios */}
          <div className="landingSampleCard">
            <div className="landingSampleLabel">Price scenarios</div>
            <div className="landingScenarioGrid">
              {DEMO.scenarios.map((s) => (
                <div key={s.label} style={{ background: "rgba(255,255,255,0.04)", borderRadius: 10, padding: 16, borderTop: `3px solid ${s.color}` }}>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", letterSpacing: "0.1em", textTransform: "uppercase", fontWeight: 600 }}>{s.label}</div>
                  <div style={{ fontSize: "1.4rem", fontWeight: 700, color: s.color, margin: "4px 0" }}>${s.price}</div>
                  <span style={{ fontSize: "0.72rem", background: `${s.color}18`, color: s.color, border: `1px solid ${s.color}40`, borderRadius: 10, padding: "2px 8px", fontWeight: 600 }}>
                    {s.weight}% · {s.returnPct > 0 ? "+" : ""}{s.returnPct}%
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Forensic */}
          <div className="landingSampleCard">
            <div className="landingSampleLabel">Forensic health check</div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <div style={{ padding: "12px 14px", background: "rgba(52,199,89,0.06)", border: "1px solid rgba(52,199,89,0.2)", borderRadius: 8 }}>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 6 }}>Beneish M-Score</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                  <span style={{ fontSize: "1.6rem", fontWeight: 700, color: "var(--tone-good)" }}>{DEMO.forensic.beneishM}</span>
                  <span style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--tone-good)" }}>{DEMO.forensic.beneishLabel}</span>
                </div>
              </div>
              <div style={{ padding: "12px 14px", background: "rgba(52,199,89,0.06)", border: "1px solid rgba(52,199,89,0.2)", borderRadius: 8 }}>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 6 }}>Piotroski F-Score</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                  <span style={{ fontSize: "1.6rem", fontWeight: 700, color: "var(--tone-good)" }}>{DEMO.forensic.piotroskiF}/9</span>
                  <span style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--tone-good)" }}>{DEMO.forensic.piotroskiLabel}</span>
                </div>
              </div>
            </div>
          </div>

          <div style={{ textAlign: "center", marginTop: 4 }}>
            <a href="/login" style={{ fontSize: "0.88rem", color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}>
              Get this for every holding you own →
            </a>
          </div>
        </div>
      </section>

      {/* ── Pricing ─────────────────────────────────────────────── */}
      <section id="pricing" className="landingSection">
        <h2 className="landingSectionTitle">Simple pricing</h2>
        <p className="landingSectionSub">Start free. Upgrade when you want the full picture — reviews, actions, and new-money guidance.</p>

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
          Ready to see what your portfolio really looks like?
        </h2>
        <p style={{ fontSize: "0.95rem", color: "var(--muted)", marginBottom: 28, lineHeight: 1.6 }}>
          Start free. No credit card required.
        </p>
        <div className="landingCtas">
          <a href="/login?plan=investor" className="landingCtaPrimary">Start 14-day free trial</a>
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
        <div className="landingFooterCopy">© 2026 Onyx</div>
      </footer>
    </div>
  );
}
