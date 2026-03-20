"use client";

import React, { useState } from "react";

// ─── Plan data ────────────────────────────────────────────────────────────────

const PLANS = [
  {
    id: "starter",
    name: "Starter",
    monthlyPrice: 0,
    annualPrice: 0,
    badge: null as string | null,
    desc: "Track your portfolio and get AI-powered general advice. Free forever, no card required.",
    cta: "Start for free",
    ctaHref: "/login?mode=signup",
    featured: false,
    isPro: false,
    features: [
      { text: "Portfolio tracking (CSV + Plaid)", included: true },
      { text: "AI advisor — general portfolio advice", included: true },
      { text: "Price & momentum signals", included: true },
      { text: "Basic screener rankings", included: true },
      { text: "Portfolio X-Ray risk analysis", included: true },
      { text: "Deep stock analysis & recommendations", included: false },
      { text: "Forward models & thesis management", included: false },
      { text: "Earnings calendar & reviews", included: false },
    ],
  },
  {
    id: "investor",
    name: "Investor",
    monthlyPrice: 29,
    annualPrice: 19,
    launchPrice: true,
    originalMonthly: 29,
    badge: "Launch offer" as string | null,
    desc: "Everything you need — deep AI research on up to 75 stocks, forward models, thesis management, and stock-specific advice from Alex.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?mode=signup&plan=investor",
    featured: true,
    isPro: false,
    features: [
      { text: "Everything in Starter", included: true },
      { text: "Deep coverage — up to 75 stocks", included: true },
      { text: "AI advisor — stock-specific recommendations", included: true },
      { text: "Full signal suite (forensic, insider, options flow, news)", included: true },
      { text: "Forward DCF models + scenario analysis", included: true },
      { text: "Thesis management & conviction tracking", included: true },
      { text: "Debate agent — bull vs bear AI analysis", included: true },
      { text: "Earnings calendar, previews & reviews", included: true },
      { text: "Rebalance plan & trade actions", included: true },
      { text: "Performance & signal attribution", included: true },
      { text: "Short book — AI short candidates", included: true },
      { text: "Company knowledge base", included: true },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: -1,
    annualPrice: -1,
    badge: "For teams" as string | null,
    desc: "Built for boutique RIAs and emerging fund managers. Multi-seat access, client portfolios, and white-label reports.",
    cta: "Contact us →",
    ctaHref: "mailto:contact@example.com?subject=Pro%20Plan%20Inquiry",
    featured: false,
    isPro: true,
    features: [
      { text: "Everything in Investor", included: true },
      { text: "Custom coverage limits", included: true },
      { text: "Multi-seat team access", included: true },
      { text: "Up to 50 client portfolios", included: true },
      { text: "White-label PDF reports", included: true },
      { text: "Shared coverage universe", included: true },
      { text: "Dedicated onboarding", included: true },
      { text: "Priority support", included: true },
    ],
  },
] as const;

// ─── Comparison table rows ─────────────────────────────────────────────────────

const TABLE_SECTIONS = [
  {
    label: "Research",
    rows: [
      { feature: "Deep AI stock analyses", starter: "—", investor: "Unlimited" },
      { feature: "Signal suite (price, momentum, RSI)", starter: "✓", investor: "✓" },
      { feature: "Forensic signals (Beneish M, Piotroski F)", starter: "—", investor: "✓" },
      { feature: "Options flow signal", starter: "—", investor: "✓" },
      { feature: "Insider activity signal", starter: "—", investor: "✓" },
      { feature: "News sentiment signal", starter: "—", investor: "✓" },
      { feature: "Debate agent (bull vs bear AI)", starter: "—", investor: "✓" },
      { feature: "Forward DCF + scenario models", starter: "—", investor: "✓" },
      { feature: "Company knowledge base", starter: "—", investor: "✓" },
    ],
  },
  {
    label: "Coverage & Screening",
    rows: [
      { feature: "Active coverage (deep monitoring)", starter: "—", investor: "75 stocks" },
      { feature: "Personalized screener rankings", starter: "—", investor: "✓" },
      { feature: "Short book (AI short candidates)", starter: "—", investor: "✓" },
    ],
  },
  {
    label: "Earnings",
    rows: [
      { feature: "Earnings calendar", starter: "—", investor: "✓" },
      { feature: "Pre-earnings AI preview", starter: "—", investor: "✓" },
      { feature: "Post-earnings thesis review", starter: "—", investor: "✓" },
    ],
  },
  {
    label: "Portfolio",
    rows: [
      { feature: "Portfolio sync (Plaid, Schwab, CSV)", starter: "✓", investor: "✓" },
      { feature: "Portfolio X-Ray & risk flags", starter: "✓", investor: "✓" },
      { feature: "Alignment score & forensic flags", starter: "—", investor: "✓" },
      { feature: "Rebalance plan & trade actions", starter: "—", investor: "✓" },
      { feature: "Risk budget & position sizing", starter: "—", investor: "✓" },
      { feature: "Factor exposure (beta, size, value, momentum)", starter: "—", investor: "✓" },
      { feature: "Performance attribution", starter: "—", investor: "✓" },
      { feature: "Conviction accuracy tracking", starter: "—", investor: "✓" },
    ],
  },
  {
    label: "AI Advisor (Alex)",
    rows: [
      { feature: "General portfolio advice", starter: "✓", investor: "✓" },
      { feature: "Stock-specific buy/sell recommendations", starter: "—", investor: "✓" },
      { feature: "Conversation memory", starter: "✓", investor: "✓" },
    ],
  },
  {
    label: "Support",
    rows: [
      { feature: "Community support", starter: "✓", investor: "✓" },
      { feature: "Email support", starter: "—", investor: "✓" },
    ],
  },
];

// ─── Competitor comparison ────────────────────────────────────────────────────

const COMPETITOR_ROWS = [
  {
    feature: "Price",
    onyx: "$19/mo launch (free tier available)",
    seekingAlpha: "$239/yr (~$20/mo)",
    koyfin: "$179/yr (~$15/mo)",
    bloomberg: "$25,000+/yr",
  },
  {
    feature: "AI analyst thesis (per stock)",
    onyx: "✓ Full synthesis",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "✗",
  },
  {
    feature: "Personalised to your portfolio",
    onyx: "✓",
    seekingAlpha: "Partial",
    koyfin: "✗",
    bloomberg: "✗",
  },
  {
    feature: "Forensic signals (Beneish, Piotroski)",
    onyx: "✓",
    seekingAlpha: "Partial",
    koyfin: "✗",
    bloomberg: "✓",
  },
  {
    feature: "Forward DCF + scenario models",
    onyx: "✓",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "✓",
  },
  {
    feature: "Debate agent (bull vs bear AI)",
    onyx: "✓",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "✗",
  },
  {
    feature: "Conviction score + thesis updates",
    onyx: "✓",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "✗",
  },
  {
    feature: "Portfolio rebalance plan",
    onyx: "✓",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "Limited",
  },
  {
    feature: "SEC filing synthesis (XBRL + text)",
    onyx: "✓",
    seekingAlpha: "Partial",
    koyfin: "✗",
    bloomberg: "✓",
  },
];

// ─── FAQ ──────────────────────────────────────────────────────────────────────

const FAQS = [
  {
    q: "Is the free trial really free?",
    a: "Yes. The Investor trial runs for 14 days with full access — no credit card required to start. We'll remind you before the trial ends.",
  },
  {
    q: "What is \"active coverage\"?",
    a: "Active coverage stocks get the full treatment on every scheduler run: earnings previews, thesis updates, forward models, and debate agent analysis. Starter users get portfolio tracking and general advice with no deep analysis scheduling.",
  },
  {
    q: "Can I import my existing portfolio?",
    a: "Yes — you can connect via Plaid (10,000+ brokers including IBKR, Fidelity, Vanguard, E*Trade), direct Schwab OAuth, or upload a CSV with your holdings. Portfolio tracking is free on all plans.",
  },
  {
    q: "Can I cancel anytime?",
    a: "Absolutely. Cancel from your Settings page at any time. You keep access until the end of your current billing period. No lock-in.",
  },
  {
    q: "Do you offer team or institutional plans?",
    a: "Yes — our Pro plan is designed for boutique RIAs and fund managers who need multi-seat access, client portfolio management, and white-label reports. Contact us for custom pricing.",
  },
  {
    q: "Will this actually help me beat the market?",
    a: "Onyx is designed to give you the same quality of research a buy-side analyst team uses — systematic, bias-reduced, and grounded in primary sources (SEC filings, earnings, forensic accounting). We track our own conviction accuracy and target a hit rate above 55% on buy calls outperforming the S&P 500. That said, no system guarantees returns. Onyx improves your decision process — the same way a great research analyst does — but markets are inherently unpredictable.",
  },
];

// ─── Component ────────────────────────────────────────────────────────────────

export default function PricingPage() {
  const [annual, setAnnual] = useState(true);

  function displayPrice(plan: typeof PLANS[number]) {
    if (plan.monthlyPrice === 0) return "0";
    return annual ? String(plan.annualPrice) : String(plan.monthlyPrice);
  }

  function savingsLabel(plan: typeof PLANS[number]) {
    if (plan.monthlyPrice === 0) return "";
    const saving = Math.round((1 - plan.annualPrice / plan.monthlyPrice) * 100);
    return annual ? `Save ${saving}% vs monthly` : `Save ${Math.round((1 - plan.annualPrice / plan.monthlyPrice) * 100)}% with annual`;
  }

  return (
    <div className="pricingPage">

      {/* ── Nav ───────────────────────────────────────────────── */}
      <nav className="pricingNav">
        <a href="/" className="pricingNavBrand">Onyx</a>
        <div className="pricingNavLinks">
          <a href="/demo" className="pricingNavLink">Live demo</a>
          <a href="/login" className="pricingNavLink">Sign in</a>
          <a href="/login?mode=signup" className="pricingNavCta">Get started</a>
        </div>
      </nav>

      {/* ── Hero ──────────────────────────────────────────────── */}
      <div className="pricingHero">
        <h1 className="pricingHeadline">
          Sharper investment decisions,<br />
          <span className="pricingHeadlineAccent">powered by AI and grounded in data.</span>
        </h1>
        <p className="pricingSubhead">
          Start with your portfolio, a company, or a question. Get evidence-backed analysis that helps you build conviction.
        </p>
      </div>

      {/* ── Billing toggle ────────────────────────────────────── */}
      <div className="pricingToggleRow">
        <span style={{ opacity: annual ? 0.55 : 1 }}>Monthly</span>
        <button
          className={`pricingToggle ${annual ? "pricingToggleOn" : ""}`}
          onClick={() => setAnnual(!annual)}
          aria-label="Toggle annual billing"
        >
          <span className={`pricingToggleThumb ${annual ? "pricingToggleThumbOn" : ""}`} />
        </button>
        <span style={{ opacity: annual ? 1 : 0.55 }}>
          Annual <span className="pricingToggleSave">20% off</span>
        </span>
      </div>

      {/* ── Plan cards ────────────────────────────────────────── */}
      <div className="pricingGrid">
        {PLANS.map((plan) => (
          <div
            key={plan.id}
            className={`pricingCard ${plan.featured ? "pricingCardFeatured" : ""}`}
          >
            {plan.badge && (
              <div className="pricingFeaturedBadge">{plan.badge}</div>
            )}

            <div className={`pricingPlanName ${plan.featured ? "pricingPlanNameFeatured" : ""}`}>
              {plan.name}
            </div>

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
                  <span className="pricingAmount">{displayPrice(plan)}</span>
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
              {"launchPrice" in plan && plan.launchPrice && annual && (
                <>Billed ${plan.annualPrice * 12}/yr · Launch pricing</>
              )}
              {"launchPrice" in plan && plan.launchPrice && !annual && (
                <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualPrice}/mo billed annually</span>
              )}
              {!("launchPrice" in plan && plan.launchPrice) && plan.monthlyPrice > 0 && annual && (
                <>Billed ${plan.annualPrice * 12}/yr · {savingsLabel(plan)}</>
              )}
              {!("launchPrice" in plan && plan.launchPrice) && plan.monthlyPrice > 0 && !annual && (
                <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualPrice}/mo billed annually</span>
              )}
              {plan.isPro && (
                <span style={{ color: "var(--muted)", opacity: 0.7 }}>Tailored to your team</span>
              )}
            </div>

            <a
              href={plan.ctaHref}
              className={`pricingCta ${plan.featured ? "pricingCtaFeatured" : "pricingCtaSecondary"}`}
            >
              {plan.cta}
            </a>

            <div className="pricingDivider" />

            <ul className="pricingFeatureList">
              {plan.features.map((f, i) => (
                <li
                  key={i}
                  className={`pricingFeatureItem ${f.included ? "" : "dim"}`}
                >
                  {f.included ? (
                    <span className={`pricingCheck ${plan.featured ? "pricingCheckFeatured" : ""}`}>✓</span>
                  ) : (
                    <span className="pricingDash">–</span>
                  )}
                  {f.text}
                </li>
              ))}
            </ul>

            {plan.isPro && (
              <p style={{ fontSize: "0.75rem", color: "rgba(166,176,192,0.5)", margin: "16px 0 0", textAlign: "center", lineHeight: 1.5 }}>
                Design partner offer: 6 months free in exchange for weekly feedback calls.
              </p>
            )}
          </div>
        ))}
      </div>

      {/* ── Comparison table ──────────────────────────────────── */}
      <div className="pricingCompare">
        <div className="pricingCompareTitleRow">
          <h2 className="pricingCompareTitle">Full feature comparison</h2>
          <p className="pricingCompareSub">
            Starter vs Investor — everything you need to choose
          </p>
        </div>

        <div style={{ overflowX: "auto" }}>
          <table className="pricingTable">
            <thead>
              <tr>
                <th style={{ width: "50%" }}>Feature</th>
                <th>Starter</th>
                <th className="pricingTableAccentCol">Investor</th>
              </tr>
            </thead>
            <tbody>
              {TABLE_SECTIONS.map((section) => (
                <React.Fragment key={section.label}>
                  <tr className="pricingTableSection">
                    <td colSpan={3}>{section.label}</td>
                  </tr>
                  {section.rows.map((row) => (
                    <tr key={row.feature}>
                      <td style={{ color: "var(--muted)" }}>{row.feature}</td>
                      <td>
                        {row.starter === "✓" ? (
                          <span className="pricingTableCheck">✓</span>
                        ) : row.starter === "—" ? (
                          <span className="pricingTableDash">–</span>
                        ) : (
                          <span className="pricingTableVal">{row.starter}</span>
                        )}
                      </td>
                      <td className="pricingTableAccentCol">
                        {row.investor === "✓" ? (
                          <span className="pricingTableCheck">✓</span>
                        ) : row.investor === "—" ? (
                          <span className="pricingTableDash">–</span>
                        ) : (
                          <span className="pricingTableVal">{row.investor}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* ── vs Competitors ────────────────────────────────────── */}
      <div className="pricingCompare" style={{ marginTop: 72 }}>
        <div className="pricingCompareTitleRow">
          <h2 className="pricingCompareTitle">How we compare</h2>
          <p className="pricingCompareSub">
            Institutional-depth research at a fraction of the cost
          </p>
        </div>

        <div style={{ overflowX: "auto" }}>
          <table className="pricingTable pricingCompetitorTable">
            <thead>
              <tr>
                <th style={{ width: "32%" }}>Feature</th>
                <th className="pricingTableAccentCol">Onyx</th>
                <th>Seeking Alpha</th>
                <th>Koyfin</th>
                <th>Bloomberg</th>
              </tr>
            </thead>
            <tbody>
              {COMPETITOR_ROWS.map((row) => (
                <tr key={row.feature}>
                  <td style={{ color: "var(--muted)" }}>{row.feature}</td>
                  <td className="pricingTableAccentCol">
                    {row.onyx === "✓" || row.onyx.startsWith("✓") ? (
                      <><span className="pricingTableCheck">✓</span>{row.onyx.slice(1).trim() ? <span className="pricingTableVal"> {row.onyx.slice(1).trim()}</span> : null}</>
                    ) : row.onyx === "✗" ? (
                      <span className="pricingTableDash">–</span>
                    ) : (
                      <span className="pricingTableVal">{row.onyx}</span>
                    )}
                  </td>
                  <td>
                    {row.seekingAlpha === "✓" ? <span className="pricingTableCheck">✓</span> : row.seekingAlpha === "✗" ? <span className="pricingTableDash">–</span> : <span className="pricingTableVal" style={{ color: "var(--muted)" }}>{row.seekingAlpha}</span>}
                  </td>
                  <td>
                    {row.koyfin === "✓" ? <span className="pricingTableCheck">✓</span> : row.koyfin === "✗" ? <span className="pricingTableDash">–</span> : <span className="pricingTableVal" style={{ color: "var(--muted)" }}>{row.koyfin}</span>}
                  </td>
                  <td>
                    {row.bloomberg === "✓" ? <span className="pricingTableCheck">✓</span> : row.bloomberg === "✗" ? <span className="pricingTableDash">–</span> : <span className="pricingTableVal" style={{ color: "var(--muted)" }}>{row.bloomberg}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p style={{ textAlign: "center", fontSize: "0.75rem", color: "rgba(166,176,192,0.5)", marginTop: 12 }}>
          Competitor data based on publicly available pricing and feature pages as of March 2026.
        </p>
      </div>

      {/* ── FAQ ───────────────────────────────────────────────── */}
      <div className="pricingFaq">
        <h2 className="pricingFaqTitle">Frequently asked questions</h2>
        {FAQS.map((faq, i) => (
          <div key={i} className="pricingFaqItem">
            <p className="pricingFaqQ">{faq.q}</p>
            <p className="pricingFaqA">{faq.a}</p>
          </div>
        ))}
      </div>

      {/* ── Footer CTA ────────────────────────────────────────── */}
      <div className="pricingFooterCta">
        <h2 className="pricingFooterCtaTitle">Ready to get started?</h2>
        <p className="pricingFooterCtaSub">
          Join investors who use Onyx to research smarter, stay aligned,
          and track their conviction over time.
        </p>
        <div style={{ display: "flex", gap: 20, justifyContent: "center", flexWrap: "wrap", alignItems: "center" }}>
          <a href="/login?mode=signup&plan=investor" className="pricingNavCta" style={{ padding: "13px 32px", fontSize: "1rem" }}>
            Start 14-day free trial
          </a>
          <a href="/login?mode=signup" style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--muted)", textDecoration: "none" }}>
            or start free →
          </a>
        </div>
      </div>

      {/* ── Footer links ──────────────────────────────────────── */}
      <div className="pricingFooterLinks">
        <a href="/">Home</a>
        <a href="/login">Sign in</a>
        <a href="/privacy">Privacy Policy</a>
        <span style={{ color: "rgba(166,176,192,0.4)" }}>© 2026 Onyx</span>
      </div>

    </div>
  );
}
