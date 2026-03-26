"use client";

import { useState } from "react";

// ─── Plan data ────────────────────────────────────────────────────────────────

const PLANS = [
  {
    id: "starter",
    name: "Starter",
    monthlyPrice: 0,
    annualPrice: 0,
    badge: null as string | null,
    desc: "Get a feel for AI-powered research. Free forever, no card required.",
    cta: "Start for free",
    ctaHref: "/login?mode=signup",
    featured: false,
    features: [
      { text: "5 deep AI analyses per month", included: true },
      { text: "Watchlist up to 15 stocks", included: true },
      { text: "Price & momentum signals", included: true },
      { text: "Basic screener rankings", included: true },
      { text: "Portfolio sync & alignment score", included: false },
      { text: "Forensic & insider signals", included: false },
      { text: "Earnings calendar & previews", included: false },
      { text: "Rebalance plan & trade actions", included: false },
    ],
  },
  {
    id: "investor",
    name: "Investor",
    monthlyPrice: 15,
    annualPrice: 12,
    badge: "Best value" as string | null,
    desc: "Institutional-grade research for less than your Netflix subscription. 14-day free trial, no card required.",
    cta: "Start free trial",
    ctaHref: "/login?mode=signup&plan=investor",
    featured: true,
    features: [
      { text: "Unlimited deep AI analyses", included: true },
      { text: "Active coverage up to 30 stocks", included: true },
      { text: "Full signal suite — forensic, options flow, insider, news", included: true },
      { text: "Portfolio sync (Plaid + Schwab + CSV)", included: true },
      { text: "Alignment score + rebalance plan", included: true },
      { text: "Earnings calendar, previews & reviews", included: true },
      { text: "Thesis management & updates", included: true },
      { text: "Performance attribution", included: false },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: 79,
    annualPrice: 63,
    badge: null as string | null,
    desc: "For power users who want every edge — deep models, debate agent, and attribution.",
    cta: "Start free trial",
    ctaHref: "/login?mode=signup&plan=pro",
    featured: false,
    features: [
      { text: "Everything in Investor", included: true },
      { text: "Active coverage up to 75 stocks", included: true },
      { text: "Debate agent — multi-perspective AI analysis", included: true },
      { text: "Forward DCF models + scenario analysis", included: true },
      { text: "Company knowledge base", included: true },
      { text: "Brinson attribution + signal attribution", included: true },
      { text: "Short book — AI short candidates", included: true },
      { text: "Priority support", included: true },
    ],
  },
] as const;

// ─── Comparison table rows ─────────────────────────────────────────────────────

const TABLE_SECTIONS = [
  {
    label: "Research",
    rows: [
      { feature: "Deep AI analyses / month", starter: "5", investor: "Unlimited", pro: "Unlimited" },
      { feature: "Signal suite (price, momentum, RSI)", starter: "✓", investor: "✓", pro: "✓" },
      { feature: "Forensic signals (Beneish M, Piotroski F)", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Options flow signal", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Insider activity signal", starter: "—", investor: "✓", pro: "✓" },
      { feature: "News sentiment signal", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Debate agent (bull vs bear AI)", starter: "—", investor: "—", pro: "✓" },
      { feature: "Forward DCF + scenario models", starter: "—", investor: "—", pro: "✓" },
      { feature: "Company knowledge base", starter: "—", investor: "—", pro: "✓" },
    ],
  },
  {
    label: "Coverage & Screening",
    rows: [
      { feature: "Watchlist size", starter: "15", investor: "Unlimited", pro: "Unlimited" },
      { feature: "Active coverage (deep monitoring)", starter: "—", investor: "30", pro: "75" },
      { feature: "Personalized screener rankings", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Short book (AI short candidates)", starter: "—", investor: "—", pro: "✓" },
    ],
  },
  {
    label: "Earnings",
    rows: [
      { feature: "Earnings calendar", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Pre-earnings AI preview", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Post-earnings thesis review", starter: "—", investor: "✓", pro: "✓" },
    ],
  },
  {
    label: "Portfolio",
    rows: [
      { feature: "Portfolio sync (Plaid, Schwab, CSV)", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Alignment score & forensic flags", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Rebalance plan & trade actions", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Risk budget & position sizing", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Factor exposure (beta, size, value, momentum)", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Brinson performance attribution", starter: "—", investor: "—", pro: "✓" },
      { feature: "Signal attribution", starter: "—", investor: "—", pro: "✓" },
      { feature: "Conviction accuracy tracking", starter: "—", investor: "✓", pro: "✓" },
    ],
  },
  {
    label: "Support",
    rows: [
      { feature: "Community support", starter: "✓", investor: "✓", pro: "✓" },
      { feature: "Email support", starter: "—", investor: "✓", pro: "✓" },
      { feature: "Priority support", starter: "—", investor: "—", pro: "✓" },
    ],
  },
];

// ─── Competitor comparison ────────────────────────────────────────────────────

const COMPETITOR_ROWS = [
  {
    feature: "Price",
    onyx: "Free – $79/mo (Investor: $15/mo)",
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
    onyx: "✓ Pro tier",
    seekingAlpha: "✗",
    koyfin: "✗",
    bloomberg: "✓",
  },
  {
    feature: "Debate agent (bull vs bear AI)",
    onyx: "✓ Pro tier",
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
    onyx: "✓ Investor+",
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
    a: "Yes. The Investor and Pro trials run for 14 days with full access — no credit card required to start. We'll remind you before the trial ends.",
  },
  {
    q: "What counts as a \"deep AI analysis\"?",
    a: "A deep analysis is when Onyx runs the full signal pipeline on a stock — scoring 15+ signals, generating a thesis, running forensic checks, and producing a conviction score. Quick lookups and screening don't count against this limit.",
  },
  {
    q: "What is \"active coverage\"?",
    a: "Active coverage stocks get the full treatment on every scheduler run: earnings previews, thesis updates, forward models, and debate agent analysis. Starter users get watchlist-level data (price, momentum) with no deep analysis scheduling.",
  },
  {
    q: "Can I import my existing portfolio?",
    a: "Yes — on Investor and Pro plans you can connect via Plaid (10,000+ brokers including IBKR, Fidelity, Vanguard, E*Trade), direct Schwab OAuth, or upload a CSV with your holdings.",
  },
  {
    q: "Can I cancel anytime?",
    a: "Absolutely. Cancel from your Settings page at any time. You keep access until the end of your current billing period. No lock-in.",
  },
  {
    q: "Will this actually help me beat the market?",
    a: "Onyx is designed to give you the same quality of research a buy-side analyst team uses — systematic, bias-reduced, and grounded in primary sources (SEC filings, earnings, forensic accounting). We track our own conviction accuracy and target a ≥55% hit rate on buy calls outperforming the S&P 500. That said, no system guarantees returns. Onyx improves your decision process — the same way a great research analyst does — but markets are inherently unpredictable. We believe better process leads to better outcomes over time.",
  },
  {
    q: "Do you offer team or institutional plans?",
    a: "Yes — Fund Manager is coming Q3 2026 at $299/month for 5 seats, with client portfolio management and white-label PDF reports. It's designed to replace a Bloomberg Terminal seat at 1/30th the cost. Join the waitlist above to get early access and founding pricing.",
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
          <a href="/demo" className="btn" style={{ fontSize: 13, padding: "7px 14px" }}>Live demo</a>
          <a href="/login" className="btn" style={{ fontSize: 13, padding: "7px 14px" }}>Sign in</a>
          <a href="/login?mode=signup" className="btn btnPrimary" style={{ fontSize: 13, padding: "7px 14px" }}>
            Get started
          </a>
        </div>
      </nav>

      {/* ── Hero ──────────────────────────────────────────────── */}
      <div className="pricingHero">
        <div className="pricingEyebrow">Pricing</div>
        <h1 className="pricingHeadline">
          Institutional-grade equity research<br />
          <span className="pricingHeadlineAccent">for less than your Netflix subscription.</span>
        </h1>
        <p className="pricingSubhead">
          Start free. The Investor plan is $15/month — less than Netflix Standard ($15.49).
          All paid plans include a 14-day free trial, no credit card required.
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

      {/* ── Money-back guarantee ──────────────────────────────── */}
      <div className="pricingGuaranteeBadge">
        <span className="pricingGuaranteeIcon">🛡</span>
        <span>
          <strong>30-day money-back guarantee</strong> — if you&apos;re not satisfied in the first 30 days, we&apos;ll refund you in full. No questions asked.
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

            <div className="pricingPrice">
              {plan.monthlyPrice > 0 && (
                <span className="pricingCurrency">$</span>
              )}
              <span className="pricingAmount">{displayPrice(plan)}</span>
              {plan.monthlyPrice > 0 && (
                <span className="pricingPeriod">/mo</span>
              )}
              {plan.monthlyPrice === 0 && (
                <span className="pricingPeriod" style={{ fontSize: "1.4rem", fontWeight: 700 }}>Free</span>
              )}
            </div>

            <div className="pricingPriceAnnual">
              {plan.monthlyPrice > 0 && annual && (
                <>Billed ${plan.annualPrice * 12}/yr · {savingsLabel(plan)}</>
              )}
              {plan.monthlyPrice > 0 && !annual && (
                <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualPrice}/mo billed annually</span>
              )}
            </div>

            <p className="pricingDesc">{plan.desc}</p>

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
          </div>
        ))}
      </div>

      {/* ── Bloomberg value anchor ────────────────────────────── */}
      <div className="pricingValueAnchor">
        <span className="pricingValueAnchorItem" style={{ opacity: 0.5 }}>
          Bloomberg Terminal: <strong>$2,083/mo</strong>
        </span>
        <span className="pricingValueAnchorDivider">|</span>
        <span className="pricingValueAnchorItem">
          Invest Copilot Pro: <strong>$79/mo</strong>
        </span>
        <span className="pricingValueAnchorDivider">|</span>
        <span className="pricingValueAnchorItem" style={{ color: "var(--accent)" }}>
          Same research quality, 1/26th the cost
        </span>
      </div>

      {/* ── Fund Manager waitlist card ─────────────────────────── */}
      <div className="pricingFundManagerCard">
        <div className="pricingFundManagerBadge">Coming Q3 2026</div>
        <div className="pricingFundManagerTitle">Fund Manager</div>
        <div className="pricingFundManagerPrice">
          <span className="pricingCurrency">$</span>
          <span style={{ fontSize: "2.4rem", fontWeight: 800 }}>299</span>
          <span className="pricingPeriod">/mo</span>
          <span style={{ fontSize: "0.85rem", color: "var(--muted)", marginLeft: 8 }}>· 5 seats</span>
        </div>
        <p className="pricingFundManagerDesc">
          Built for boutique RIAs and emerging fund managers. Replace your Bloomberg seat with 5 analyst-grade research seats, client-ready PDF reports, and white-label branding.
        </p>
        <div className="pricingFundManagerFeatures">
          <div className="pricingFundManagerFeature">5 team seats · shared coverage universe</div>
          <div className="pricingFundManagerFeature">Up to 50 client portfolios</div>
          <div className="pricingFundManagerFeature">White-label PDF reports</div>
          <div className="pricingFundManagerFeature">All Pro features included</div>
        </div>
        <a
          href="mailto:contact@example.com?subject=Fund%20Manager%20Waitlist"
          className="btn btnPrimary pricingFundManagerCta"
        >
          Join the waitlist →
        </a>
        <p className="pricingFundManagerFootnote">
          Design partner offer: 6 months free in exchange for weekly feedback calls.
          Join 50+ fund managers already on the waitlist.
        </p>
      </div>

      {/* ── Comparison table ──────────────────────────────────── */}
      <div className="pricingCompare">
        <div className="pricingCompareTitleRow">
          <h2 className="pricingCompareTitle">Full feature comparison</h2>
          <p className="pricingCompareSub">
            Everything you need to make the right choice
          </p>
        </div>

        <div style={{ overflowX: "auto" }}>
          <table className="pricingTable">
            <thead>
              <tr>
                <th style={{ width: "40%" }}>Feature</th>
                <th>Starter</th>
                <th className="pricingTableAccentCol">Investor</th>
                <th>Pro</th>
              </tr>
            </thead>
            <tbody>
              {TABLE_SECTIONS.map((section) => (
                <>
                  <tr key={section.label} className="pricingTableSection">
                    <td colSpan={4}>{section.label}</td>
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
                      <td>
                        {row.pro === "✓" ? (
                          <span className="pricingTableCheck">✓</span>
                        ) : row.pro === "—" ? (
                          <span className="pricingTableDash">–</span>
                        ) : (
                          <span className="pricingTableVal">{row.pro}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </>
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
        <div style={{ display: "flex", gap: 12, justifyContent: "center", flexWrap: "wrap" }}>
          <a href="/login?mode=signup" className="btn btnPrimary" style={{ padding: "13px 32px", fontSize: "1rem" }}>
            Start for free
          </a>
          <a href="/login?mode=signup&plan=investor" className="btn" style={{ padding: "13px 32px", fontSize: "1rem" }}>
            Try Investor — 14 days free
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
