"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/providers/AuthProvider";

// ─── Plan data (extracted from pricing page) ─────────────────────────────────

const PLANS = [
  {
    id: "starter",
    name: "Starter",
    monthlyPrice: 0,
    annualPrice: 0,
    badge: null as string | null,
    desc: "Import your portfolio, see what's working and what's not, and chat with Dawo — free forever.",
    cta: "Start for free",
    ctaHref: "/login",
    featured: false,
    isPro: false,
    comingSoon: false,
    features: [
      { text: "Unified portfolio (CSV + broker sync)", included: true },
      { text: "Holdings, P&L, sector breakdown", included: true },
      { text: "Concentration flags", included: true },
      { text: "Stock research (1 per day — verdict + key signals)", included: true },
      { text: "Top 3 daily stock ideas", included: true },
      { text: "AI chat with Dawo (3 messages/day)", included: true },
      { text: "Portfolio simulation + screener", included: false },
      { text: "Deep research (forensics, valuation, sell-side, sentiment)", included: false },
      { text: "Risk analytics + new-money allocator", included: false },
      { text: "Unlimited chat + research", included: false },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    monthlyPrice: 19,
    annualPrice: 149,
    annualMonthly: 12,
    badge: "Best value" as string | null,
    desc: "Unlimited research, portfolio reviews, risk analytics, and deep AI analysis on every holding.",
    cta: "Start 14-day free trial",
    ctaHref: "/login?plan=pro",
    featured: true,
    isPro: false,
    comingSoon: false,
    features: [
      { text: "Everything in Starter — unlimited", included: true },
      { text: "Unlimited AI chat + stock research", included: true },
      { text: "Portfolio review + action recommendations", included: true },
      { text: "Trade simulation + natural language screener", included: true },
      { text: "Deep research: forensics, valuation, sell-side, sentiment", included: true },
      { text: "Deep coverage on all your holdings with living thesis", included: true },
      { text: "Risk analytics (VaR, drawdown, volatility)", included: true },
      { text: "New-money allocator with impact preview", included: true },
      { text: "Management tone + guidance analysis from SEC filings", included: true },
    ],
  },
  {
    id: "advisor",
    name: "Advisor",
    monthlyPrice: 49,
    annualPrice: 399,
    annualMonthly: 33,
    badge: "Coming soon" as string | null,
    desc: "For financial advisors managing client portfolios. Multi-account support, team seats, and client-ready reports.",
    cta: "Join the waitlist",
    ctaHref: "/contact?reason=waitlist",
    featured: false,
    isPro: false,
    comingSoon: true,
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
] as const;

const FAQS = [
  {
    q: "Is the free trial really free?",
    a: "Yes. The Pro trial runs for 14 days with full access — no credit card required. We'll remind you before it ends.",
  },
  {
    q: "What can I do on the Starter plan?",
    a: "Upload your portfolio and see your holdings with sector breakdown and risk flags. Get research on 1 stock a day, 3 daily stock ideas, and chat with Dawo 3 times a day. Upgrade to Pro for deep research, portfolio reviews, and unlimited access.",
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
    a: "Earnings quality and accounting checks, valuation models (cash flow, peer comparisons, growth expectations), risk analytics (downside risk, correlation, volatility), Wall Street analyst consensus, and management sentiment from SEC filings. Each stock gets a clear verdict with supporting evidence.",
  },
  {
    q: "How accurate is Dawo's analysis?",
    a: "We run over 70 automated tests that validate Dawo's outputs against established financial methods and Wall Street consensus. We believe in showing our work — not just claiming accuracy.",
  },
  {
    q: "Where does Dawo get its data?",
    a: "SEC EDGAR for financial statements and insider filings, FMP and Polygon for consensus estimates, price history, and analyst ratings, and Finnhub as a fallback. AI analysis uses Anthropic Claude and OpenAI as a fallback. Every data point is traceable to its source.",
  },
  {
    q: "Can I use Dawo with index funds / ETFs?",
    a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full verdicts including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments. Your portfolio view shows everything together.",
  },
  {
    q: "Is my portfolio data used to train AI models?",
    a: "No. Your data is never used for training. Anthropic and OpenAI API terms explicitly prohibit using API inputs for model training. Portfolio context is sent only for your analysis, encrypted in transit, and isolated per account. We don\u2019t sell data or show ads.",
  },
];

// ─── Cycling demo data (multiple stocks, animated) ──────────────────────────

const DEMO_STOCKS = [
  {
    name: "Apple Inc.", ticker: "AAPL", price: "$227.48",
    verdict: "Undervalued", verdictColor: "good" as const, conviction: 72, convictionLabel: "High",
    thesis: "Strong ecosystem lock-in with Services revenue accelerating. Trading below intrinsic value on forward FCF basis. Beneish clean, Piotroski strong at 7/9. Main risk: China revenue concentration at 19%.",
    signals: [
      { label: "Revenue trend", value: "Growing", positive: true },
      { label: "Profitability", value: "Strong margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "Raised", positive: true },
      { label: "Momentum", value: "Neutral", positive: null as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "7/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "28.4x" }, { label: "EV/EBITDA", value: "22.1x" }, { label: "FCF Yield", value: "3.8%" }, { label: "Div Yield", value: "0.5%" }],
    targets: { bear: "$195", base: "$260", bull: "$295" },
  },
  {
    name: "NVIDIA Corp.", ticker: "NVDA", price: "$131.29",
    verdict: "Fairly valued", verdictColor: "warn" as const, conviction: 58, convictionLabel: "Medium",
    thesis: "Dominant AI/datacenter moat with 80%+ GPU market share. Revenue tripled YoY but priced for perfection at 55x forward earnings. Piotroski 8/9 shows operational strength. Key risk: customer concentration in hyperscalers.",
    signals: [
      { label: "Revenue trend", value: "Surging", positive: true },
      { label: "Profitability", value: "Expanding", positive: true },
      { label: "Balance sheet", value: "Strong", positive: true },
      { label: "Guidance", value: "Beat & raised", positive: true },
      { label: "Momentum", value: "Overbought", positive: false as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "8/9", pass: true }],
    metrics: [{ label: "Fwd P/E", value: "55.2x" }, { label: "EV/EBITDA", value: "48.7x" }, { label: "FCF Yield", value: "1.2%" }, { label: "Div Yield", value: "0.02%" }],
    targets: { bear: "$95", base: "$145", bull: "$180" },
  },
  {
    name: "Costco Wholesale", ticker: "COST", price: "$1,048.32",
    verdict: "Overvalued", verdictColor: "bad" as const, conviction: 41, convictionLabel: "Low",
    thesis: "Best-in-class membership moat with 93% renewal rate. Premium valuation at 53x forward PE — 2x sector median. Piotroski 6/9 signals solid but not exceptional quality. Membership fee increase partially priced in.",
    signals: [
      { label: "Revenue trend", value: "Steady +5%", positive: true },
      { label: "Profitability", value: "Stable margins", positive: true },
      { label: "Balance sheet", value: "Healthy", positive: true },
      { label: "Guidance", value: "In-line", positive: null as boolean | null },
      { label: "Momentum", value: "Stretched", positive: false as boolean | null },
    ],
    forensics: [{ label: "Beneish", value: "Pass", pass: true }, { label: "Piotroski", value: "6/9", pass: false }],
    metrics: [{ label: "Fwd P/E", value: "53.1x" }, { label: "EV/EBITDA", value: "37.8x" }, { label: "FCF Yield", value: "1.5%" }, { label: "Div Yield", value: "0.5%" }],
    targets: { bear: "$820", base: "$980", bull: "$1,150" },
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

// ─── Locale-aware pricing (pre-auth, static conversion) ──────────────────────

type LocalePricing = { symbol: string; rate: number; code: string };

const _LOCALE_PRICING: Record<string, LocalePricing> = {
  GB: { symbol: "\u00a3", rate: 0.79, code: "GBP" },
  DE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  FR: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  NL: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  AT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  BE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  IE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  IT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  ES: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  PT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
};

const _LOCALE_PRICING_BY_CODE: Record<string, LocalePricing> = {
  EUR: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  GBP: { symbol: "\u00a3", rate: 0.79, code: "GBP" },
};

// Timezone → country code (more reliable than navigator.language for physical location)
const _TZ_COUNTRY: Record<string, string> = {
  "Europe/Amsterdam": "NL", "Europe/Berlin": "DE", "Europe/Paris": "FR",
  "Europe/Brussels": "BE", "Europe/Vienna": "AT", "Europe/Dublin": "IE",
  "Europe/Rome": "IT", "Europe/Madrid": "ES", "Europe/Lisbon": "PT",
  "Europe/London": "GB", "Europe/Zurich": "DE", "Europe/Luxembourg": "BE",
  "Europe/Helsinki": "DE", "Europe/Stockholm": "DE", "Europe/Copenhagen": "DE",
  "Europe/Oslo": "DE", "Europe/Warsaw": "DE", "Europe/Prague": "DE",
};

function _detectLocalePricing(): LocalePricing | null {
  if (typeof navigator === "undefined") return null;
  // 1. Try timezone (most reliable for physical location)
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const tzCountry = _TZ_COUNTRY[tz];
    if (tzCountry && _LOCALE_PRICING[tzCountry]) return _LOCALE_PRICING[tzCountry];
  } catch {}
  // 2. Fall back to navigator.language country code
  const lang = navigator.language || "";
  const cc = lang.split("-")[1]?.toUpperCase();
  if (cc && _LOCALE_PRICING[cc]) return _LOCALE_PRICING[cc];
  // 3. Language-only fallback
  const langUpper = lang.split("-")[0]?.toUpperCase();
  const byLang: Record<string, string> = { DE: "DE", FR: "FR", NL: "NL", IT: "IT", ES: "ES", PT: "PT" };
  if (langUpper && byLang[langUpper]) return _LOCALE_PRICING[byLang[langUpper]];
  return null;
}

// ─── Component ───────────────────────────────────────────────────────────────

export function LandingPage() {
  const [annual, setAnnual] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [localePricing, setLocalePricing] = useState<LocalePricing | null>(null);
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoIdx, setDemoIdx] = useState(0);
  const [demoFade, setDemoFade] = useState(true);
  const { startDemoSession } = useAuth();
  const router = useRouter();

  const handleTryDemo = useCallback(async () => {
    setDemoLoading(true);
    try {
      const ok = await startDemoSession();
      if (ok) {
        router.push("/");
      }
    } finally {
      setDemoLoading(false);
    }
  }, [startDemoSession, router]);

  // Cycle demo stocks every 5s with crossfade
  useEffect(() => {
    const timer = setInterval(() => {
      setDemoFade(false);
      setTimeout(() => {
        setDemoIdx((i) => (i + 1) % DEMO_STOCKS.length);
        setDemoFade(true);
      }, 400);
    }, 5000);
    return () => clearInterval(timer);
  }, []);

  const demoStock = DEMO_STOCKS[demoIdx];
  const verdictColors: Record<string, { bg: string; border: string; text: string }> = {
    good: { bg: "rgba(52,199,89,0.12)", border: "1px solid rgba(52,199,89,0.3)", text: "var(--tone-good)" },
    warn: { bg: "rgba(255,204,0,0.12)", border: "1px solid rgba(255,204,0,0.3)", text: "var(--tone-warn)" },
    bad: { bg: "rgba(255,69,58,0.12)", border: "1px solid rgba(255,69,58,0.3)", text: "var(--tone-bad)" },
  };
  const vc = verdictColors[demoStock.verdictColor] || verdictColors.good;
  const convColor = demoStock.conviction >= 65 ? "var(--tone-good)" : demoStock.conviction >= 45 ? "var(--tone-warn)" : "var(--tone-bad)";

  // Detect visitor locale for approximate pricing
  useEffect(() => { setLocalePricing(_detectLocalePricing()); }, []);

  // Effective pricing: manual override > auto-detected > null (USD)
  const effectivePricing = currencyOverride === "USD" ? null
    : currencyOverride ? (_LOCALE_PRICING_BY_CODE[currencyOverride] ?? localePricing)
    : localePricing;

  // Scroll to hash section on mount (e.g. arriving from /benchmarks#pricing)
  useEffect(() => {
    const hash = window.location.hash.replace("#", "");
    if (hash) {
      const el = document.getElementById(hash);
      if (el) {
        setTimeout(() => el.scrollIntoView({ behavior: "smooth" }), 100);
      }
    }
  }, []);

  const statusColor = (s: "good" | "caution" | "concern") =>
    s === "good" ? "var(--tone-good)" : s === "caution" ? "var(--tone-warn)" : "var(--tone-bad)";

  const statusLabel = (s: "good" | "caution" | "concern") =>
    s === "good" ? "Good" : s === "caution" ? "Caution" : "Concern";

  const vsSpColor = (v: string) =>
    v === "Better" ? "var(--tone-good)" : v === "Worse" ? "var(--tone-bad)" : "var(--muted)";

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
          Dawo analyzes every holding you own — valuation, risk, and quality — then screens the market for what you&apos;re missing. Every result in plain English with sources. Not a chatbot. A research engine with receipts.
        </p>
        <div className="landingCtas">
          <a href="/login" className="landingCtaPrimary">Start free</a>
          <a href="/demo" className="landingCtaSecondary" onClick={(e) => { e.preventDefault(); if (!demoLoading) handleTryDemo(); }} style={{ cursor: demoLoading ? "wait" : "pointer", pointerEvents: demoLoading ? "none" : undefined }}>{demoLoading ? "Loading…" : "Try demo"}</a>
          <a href="/login" className="landingCtaSecondary">Sign in</a>
        </div>
        {/* Stats bar */}
        <div className="landingStats">
          <div className="landingStat">SEC + Wall Street data — no ads, no selling your data</div>
          <div className="landingStatDot" />
          <a href="/benchmarks" className="landingStat" style={{ color: "var(--accent)", textDecoration: "none" }}>73 published benchmarks</a>
          <div className="landingStatDot" />
          <div className="landingStat">Sources cited on every result</div>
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
              title: "Ask anything",
              desc: "Ask about your holdings, research any stock or ETF, or screen for opportunities. Dawo runs the analysis in real time — not a search engine, a research engine.",
            },
            {
              icon: "3",
              title: "Get answers, not opinions",
              desc: "Every stock gets a verdict with a conviction score — backed by forensic, valuation, and risk data. Sources cited, not hallucinated.",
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

      {/* ── Sample Stock Research (animated cycling) ─────────────── */}
      <section id="sample" className="landingSection">
        <h2 className="landingSectionTitle">See what Dawo finds in a single stock</h2>
        <p className="landingSectionSub">
          Research any stock or ETF on demand — whether you own it or not.
        </p>

        {/* Stock ticker pills */}
        <div className="landingDemoPills">
          {DEMO_STOCKS.map((s, i) => (
            <button
              key={s.ticker}
              className={`landingDemoPill${i === demoIdx ? " landingDemoPillActive" : ""}`}
              onClick={() => { setDemoFade(false); setTimeout(() => { setDemoIdx(i); setDemoFade(true); }, 200); }}
            >
              {s.ticker}
            </button>
          ))}
        </div>

        <div className="landingDemoCard" style={{ opacity: demoFade ? 1 : 0, transition: "opacity 0.4s ease" }}>
          {/* Header */}
          <div className="landingDemoHeader">
            <div>
              <div style={{ fontSize: "1.15rem", fontWeight: 700, color: "var(--text)" }}>{demoStock.name}</div>
              <div className="landingDemoTicker">{demoStock.ticker}</div>
            </div>
            <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 12 }}>
              <div className="landingDemoPrice">{demoStock.price}</div>
              <span className="landingDemoVerdictBadge" style={{ background: vc.bg, border: vc.border, color: vc.text }}>
                {demoStock.verdict}
              </span>
            </div>
          </div>

          {/* Conviction bar */}
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
            <span style={{ fontSize: "0.72rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>Conviction</span>
            <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
              <div style={{ width: `${demoStock.conviction}%`, background: convColor, height: "100%", borderRadius: 6, transition: "width 0.6s ease, background 0.4s ease" }} />
            </div>
            <div style={{ fontSize: "1.1rem", fontWeight: 700, color: convColor, minWidth: 36, textAlign: "right" }}>{demoStock.conviction}</div>
            <div style={{ fontSize: "0.72rem", color: convColor, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", minWidth: 40 }}>{demoStock.convictionLabel}</div>
          </div>

          {/* Thesis */}
          <p style={{ fontSize: "0.88rem", lineHeight: 1.65, color: "var(--muted)", margin: "0 0 16px", borderLeft: "2px solid var(--accent)", paddingLeft: 12 }}>
            {demoStock.thesis}
          </p>

          {/* Signal rows */}
          <div style={{ marginBottom: 16 }}>
            {demoStock.signals.map((s) => (
              <div key={s.label} className="landingDemoSignalRow">
                <span style={{ color: "var(--muted)" }}>{s.label}</span>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ color: "var(--text)", fontWeight: 500 }}>{s.value}</span>
                  <div
                    className="landingDemoSignalDot"
                    style={{ background: s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--tone-warn)" }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Forensic badges */}
          <div style={{ display: "flex", gap: 8, marginBottom: 16, flexWrap: "wrap" }}>
            {demoStock.forensics.map((f) => (
              <span key={f.label} className="landingDemoForensicBadge">
                <span style={{ color: f.pass ? "var(--tone-good)" : "var(--tone-warn)", marginRight: 6 }}>{f.pass ? "\u2713" : "\u26A0"}</span> {f.label}: {f.value}
              </span>
            ))}
          </div>

          {/* Metric cells */}
          <div className="landingDemoMetricGrid" style={{ marginBottom: 16 }}>
            {demoStock.metrics.map((m) => (
              <div key={m.label} className="landingDemoMetricCell">
                <div className="landingDemoMetricLabel">{m.label}</div>
                <div className="landingDemoMetricValue">{m.value}</div>
              </div>
            ))}
          </div>

          {/* Price targets */}
          <div className="landingDemoPriceTargets">
            <div className="landingDemoPtItem">
              <div className="landingDemoPtLabel">Bear</div>
              <div className="landingDemoPtValue" style={{ color: "var(--tone-bad)" }}>{demoStock.targets.bear}</div>
            </div>
            <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
            <div className="landingDemoPtItem">
              <div className="landingDemoPtLabel">Base</div>
              <div className="landingDemoPtValue" style={{ color: "var(--accent)" }}>{demoStock.targets.base}</div>
            </div>
            <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
            <div className="landingDemoPtItem">
              <div className="landingDemoPtLabel">Bull</div>
              <div className="landingDemoPtValue" style={{ color: "var(--tone-good)" }}>{demoStock.targets.bull}</div>
            </div>
          </div>
        </div>

        <p className="landingDemoDisclaimer">Sample analysis for illustration. Not a recommendation.</p>
      </section>

      {/* ── Sample Portfolio Health ─────────────────────────────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">See how Dawo analyzes a portfolio</h2>
        <p className="landingSectionSub">
          Every portfolio gets a health scorecard and stress test. Here&apos;s what it looks like.
        </p>

        {/* Health tiles */}
        <div className="landingHealthGrid">
          {DEMO_HEALTH_TILES.map((tile) => (
            <div key={tile.label} className="landingHealthTile">
              <div className="landingHealthTileLabel">{tile.label}</div>
              <div className="landingHealthTileValue">{tile.value}</div>
              <div className="landingHealthTileStatus" style={{ color: statusColor(tile.status) }}>
                {statusLabel(tile.status)}
              </div>
              <div className="landingHealthTileDetail">{tile.detail}</div>
            </div>
          ))}
        </div>

        {/* Stress test table */}
        <table className="landingStressTable">
          <thead>
            <tr>
              <th>Scenario</th>
              <th>Impact</th>
              <th>Dollar Loss</th>
              <th>vs S&amp;P</th>
            </tr>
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

        <p className="landingDemoDisclaimer">Based on a sample $50k portfolio. Your results use your actual holdings.</p>
      </section>

      {/* ── Chat Preview ────────────────────────────────────────── */}
      <section className="landingSection">
        <h2 className="landingSectionTitle">Ask Dawo anything</h2>
        <p className="landingSectionSub">
          Not a chatbot with opinions. A research engine that computes answers from your data.
        </p>

        <div className="landingChatWrap">
          <div className="landingChatBubbleUser">
            What happens to my portfolio if tech stocks drop 30%?
          </div>
          <div className="landingChatBubbleBot">
            I ran a stress test across your 12 holdings. Here&apos;s what I found:
            <ul>
              <li><strong>Portfolio impact:</strong> -26.4% (-$13,200 on $50k)</li>
              <li><strong>Worst hit:</strong> NVDA (-42%), AAPL (-31%), MSFT (-28%)</li>
              <li><strong>vs S&amp;P 500:</strong> Your portfolio drops more than S&amp;P (-22%) due to 48% tech weight</li>
              <li><strong>Actionable:</strong> Trimming NVDA to 10% would reduce tech-crash exposure by 8 points</li>
            </ul>
          </div>
        </div>

        <div className="landingChatPills">
          <span className="landingChatPill">Run forensics</span>
          <span className="landingChatPill">Stress test</span>
          <span className="landingChatPill">Compare peers</span>
          <span className="landingChatPill">Monte Carlo</span>
        </div>

        <p style={{ textAlign: "center", fontSize: "0.88rem", color: "var(--muted)", marginTop: 20, lineHeight: 1.6 }}>
          Dawo doesn&apos;t search for answers. It runs the analysis in real time and shows you the numbers.
        </p>
      </section>

      {/* ── Trust Banner ────────────────────────────────────────── */}
      <section className="landingSection">
        <div className="landingTrustSection">
          <h2 className="landingSectionTitle">Verified, not just claimed</h2>
          <div className="landingTrustStats">
            <div className="landingTrustStat">
              <div className="landingTrustStatNum">73</div>
              <div className="landingTrustStatLabel">Benchmark tests<br />against published research</div>
            </div>
            <div className="landingTrustStat">
              <div className="landingTrustStatNum">6</div>
              <div className="landingTrustStatLabel">Validation metrics<br />vs Wall Street consensus</div>
            </div>
            <div className="landingTrustStat">
              <div className="landingTrustStatNum">4</div>
              <div className="landingTrustStatLabel">Peer-reviewed sources<br />Beneish, Piotroski, Sharpe, Damodaran</div>
            </div>
          </div>
          <a href="/benchmarks" style={{ fontSize: "0.92rem", color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}>
            View benchmarks &rarr;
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
                {(() => {
                  const lp = effectivePricing;
                  const sym = lp ? lp.symbol : "$";
                  const conv = (usd: number) => lp ? Math.round(usd * lp.rate) : usd;
                  const displayPrice = annual && "annualMonthly" in plan ? conv(plan.annualMonthly as number) : conv(plan.monthlyPrice);
                  if (plan.monthlyPrice > 0) {
                    return <>
                      {annual && "annualMonthly" in plan && (
                        <span style={{ fontSize: "1.4rem", color: "var(--muted)", textDecoration: "line-through", marginRight: 6, alignSelf: "center" }}>
                          {sym}{conv(plan.monthlyPrice)}
                        </span>
                      )}
                      <span className="pricingCurrency">{sym}</span>
                      <span className="pricingAmount">{displayPrice}</span>
                      <span className="pricingPeriod">/mo</span>
                    </>;
                  }
                  return <>
                    <span className="pricingCurrency">{sym}</span>
                    <span className="pricingAmount">0</span>
                    <span className="pricingPeriod">/mo</span>
                  </>;
                })()}
              </div>

              {/* row 4: annual line */}
              <div className="pricingPriceAnnual">
                {(() => {
                  const lp = effectivePricing;
                  const sym = lp ? lp.symbol : "$";
                  const conv = (usd: number) => lp ? Math.round(usd * lp.rate) : usd;
                  if (plan.monthlyPrice > 0 && annual && "annualPrice" in plan) {
                    return <>Billed {sym}{conv(plan.annualPrice as number)}/yr · Save {Math.round((1 - (plan.annualPrice as number) / (plan.monthlyPrice * 12)) * 100)}%</>;
                  }
                  if (plan.monthlyPrice > 0 && !annual && "annualMonthly" in plan) {
                    return <span style={{ color: "var(--muted)", opacity: 0.7 }}>or {sym}{conv(plan.annualMonthly as number)}/mo billed annually</span>;
                  }
                  return <span>&nbsp;</span>;
                })()}
              </div>

              {/* row 5: CTA button */}
              <a href={plan.ctaHref} className={`pricingCta ${plan.featured ? "pricingCtaFeatured" : "pricingCtaSecondary"}`} style={plan.comingSoon ? { opacity: 0.7 } : undefined} {...(plan.ctaHref.startsWith("http") ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
                {plan.cta}
              </a>

              {/* row 6: divider */}
              <div className="pricingDivider" />

              {/* row 7: feature list */}
              <ul className="pricingFeatureList">
                {plan.features.map((f, i) => (
                  <li key={i} className={`pricingFeatureItem ${f.included ? "" : "dim"}`}>
                    {f.included ? (
                      <span className={`pricingCheck ${plan.featured ? "pricingCheckFeatured" : ""}`}>&#10003;</span>
                    ) : (
                      <span className="pricingDash">&ndash;</span>
                    )}
                    {f.text}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div style={{ textAlign: "center", marginTop: 16, fontSize: "0.8rem", color: "var(--muted)", opacity: 0.7, display: "flex", alignItems: "center", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
          <span>{effectivePricing ? `Approximate ${effectivePricing.code} prices.` : "Prices in USD."} Billed in USD via Stripe.</span>
          <span style={{ display: "inline-flex", gap: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6, padding: 2 }}>
            {["USD", "EUR", "GBP"].map(c => {
              const isActive = effectivePricing ? effectivePricing.code === c : c === "USD";
              return (
                <button
                  key={c}
                  onClick={() => setCurrencyOverride(c)}
                  style={{
                    padding: "3px 10px",
                    borderRadius: 4,
                    border: "none",
                    background: isActive ? "rgba(51,136,204,0.2)" : "transparent",
                    color: isActive ? "var(--accent)" : "var(--muted)",
                    fontSize: "0.75rem",
                    fontWeight: isActive ? 600 : 400,
                    cursor: "pointer",
                    transition: "all 0.15s",
                  }}
                >
                  {c}
                </button>
              );
            })}
          </span>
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
                <span className="landingFaqChevron">{openFaq === i ? "\u2212" : "+"}</span>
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
          Forensic checks, valuation verdicts, and stress tests on every stock you own.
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

      {/* ── Trust & Privacy ────────────────────────────────────── */}
      <section className="landingTrust">
        <h3 className="landingTrustTitle">Your portfolio, your data</h3>
        <div className="landingTrustGrid">
          <div className="landingTrustItem">
            <div className="landingTrustIcon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
            </div>
            <strong>AI-powered, not AI-trained</strong>
            <span>Your portfolio is analyzed by AI but never used to train models. Anthropic and OpenAI API terms prohibit training on your data.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
            </div>
            <strong>Encrypted at rest</strong>
            <span>Your portfolio data is encrypted in storage and isolated per account. We never store or access your brokerage login credentials.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg>
            </div>
            <strong>No ads, no data sales</strong>
            <span>Revenue comes from subscriptions, period. We don{"'"}t monetize your data, sell it to third parties, or show you ads.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
            </div>
            <strong>Transparent data sharing</strong>
            <span>Portfolio context is sent to AI providers (Anthropic, OpenAI) solely for your analysis. Full details in our <a href="/privacy" style={{ color: "var(--accent)" }}>Privacy Policy</a>.</span>
          </div>
          <div className="landingTrustItem">
            <div className="landingTrustIcon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>
            </div>
            <strong>Secure by design</strong>
            <span>Every request is authenticated and rate-limited. Financial data is handled with the same care you{"'"}d expect from your brokerage — because that{"'"}s the standard we hold ourselves to.</span>
          </div>
        </div>
      </section>

      {/* ── Footer ──────────────────────────────────────────────── */}
      <footer className="landingFooter">
        <div className="landingFooterLinks">
          <a href="#sample">Sample</a>
          <a href="/benchmarks">Benchmarks</a>
          <a href="/contact">Contact</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
        </div>
        <div className="landingFooterSocials">
          <a href="https://x.com/dawoai" target="_blank" rel="noopener noreferrer" title="X / Twitter" className="landingFooterSocialLink">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/></svg>
          </a>
          <a href="https://linkedin.com/company/dawoai" target="_blank" rel="noopener noreferrer" title="LinkedIn" className="landingFooterSocialLink">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 01-2.063-2.065 2.064 2.064 0 112.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/></svg>
          </a>
          <a href="https://discord.gg/dawo" target="_blank" rel="noopener noreferrer" title="Discord" className="landingFooterSocialLink">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M20.317 4.37a19.791 19.791 0 00-4.885-1.515.074.074 0 00-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 00-5.487 0 12.64 12.64 0 00-.617-1.25.077.077 0 00-.079-.037A19.736 19.736 0 003.677 4.37a.07.07 0 00-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 00.031.057 19.9 19.9 0 005.993 3.03.078.078 0 00.084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 00-.041-.106 13.107 13.107 0 01-1.872-.892.077.077 0 01-.008-.128 10.2 10.2 0 00.372-.292.074.074 0 01.077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 01.078.01c.12.098.246.198.373.292a.077.077 0 01-.006.127 12.299 12.299 0 01-1.873.892.077.077 0 00-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 00.084.028 19.839 19.839 0 006.002-3.03.077.077 0 00.032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 00-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
          </a>
        </div>
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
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
