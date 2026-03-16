"use client";

// ─── Mock Data — Professional AAPL Thesis (Q1 2026) ───────────────────────────
// No API call. 100% hardcoded to guarantee the demo always shows best-in-class output.

const DEMO_DATA = {
  symbol: "AAPL",
  name: "Apple Inc.",
  price: 228.44,
  view: "BUY",
  conviction: 72,
  targetBear: 185,
  targetBase: 265,
  targetBull: 320,
  upsidePct: 16.0,
  marginOfSafety: 16.2,

  thesis:
    "Apple's Services segment has reached critical mass, transforming the company from a hardware vendor into a recurring-revenue platform. With 2.35 billion active devices and Services growing 14% YoY to $26.3B last quarter — at 74.9% gross margin vs 38.2% for hardware — each new device sold increasingly monetizes a decade-long relationship. The near-term catalyst is the Apple Intelligence upgrade cycle: iPhone 16 Pro is seeing materially higher upgrade rates vs iPhone 15 Pro over the same period, signaling the market is beginning to price in the AI-feature premium. We see a path to $265 over 12 months as Services reaches 25% of revenue and India doubles from current penetration.",

  whyNow:
    "iPhone 17 cycle (Q3 2026) expected to carry $100–150 ASP premium for AI hardware tier. FY2025 buybacks retired 3.2% of diluted shares — structural EPS tailwind compounding annually.",

  scenarios: [
    {
      label: "Bear",
      weight: 25,
      price: 185,
      returnPct: -19,
      trigger: "China revenue −15%, Services decelerates to <8%, P/E compression to 22x",
    },
    {
      label: "Base",
      weight: 55,
      price: 265,
      returnPct: 16,
      trigger: "Services 14%+ sustained, iPhone 17 ASP uplift +8%, India doubles",
    },
    {
      label: "Bull",
      weight: 20,
      price: 320,
      returnPct: 40,
      trigger: "Apple Intelligence subscription monetizes ($3/mo tier), India >10% revenue",
    },
  ],

  bullCases: [
    {
      title: "Services flywheel at scale",
      body: "$96.2B FY2025 Services revenue at 74.9% gross margin. Each 1% revenue mix shift from hardware to Services adds ~$1.2B to gross profit. AppStore, iCloud+, Apple Pay all growing 10%+.",
    },
    {
      title: "India market inflection",
      body: "Manufacturing localization enabling premium pricing in world's fastest-growing smartphone market. iPhone share growing 4% → 7%; IDC projects revenue doubling by 2027.",
    },
    {
      title: "Apple Intelligence monetization",
      body: "Even $3/month opt-in from 15% of 2.35B device base = $12.7B incremental ARR at near-100% margin. iPhone 16 Pro upgrade acceleration is the leading signal.",
    },
    {
      title: "Capital return compounding",
      body: "$94.8B buybacks in FY2025 (3.2% share count reduction). At this pace, ~28% of current float retired over 10 years — structural EPS growth independent of revenue.",
    },
  ],

  bearCases: [
    {
      title: "China revenue erosion",
      body: "Greater China −5% YoY last quarter; Huawei gaining share in premium segment. Government procurement restrictions expanding. China = 17% of total revenue; every 5% decline costs ~$5B.",
    },
    {
      title: "Premium valuation at risk",
      body: "30x fwd earnings vs S&P 21x. Requires Services to sustain 15%+ growth to justify. Deceleration to sub-10% compresses DCF fair value to ~$195.",
    },
    {
      title: "Regulatory dual threat",
      body: "EU DMA requiring App Store sideloading; DOJ targeting $20B/year Google search revenue sharing deal. Combined: $8–12B annual revenue at structural risk.",
    },
    {
      title: "Hardware plateau",
      body: "iPhone units flat ~220M for 3 consecutive years. Upgrade cycle extending from 3.2 → 4.1 years. Premium pricing has a natural ceiling without meaningful hardware differentiation.",
    },
  ],

  scorecard: [
    { label: "Composite", value: 72, grade: null },
    { label: "Quality", value: 85, grade: null },
    { label: "Valuation", value: 48, grade: null },
    { label: "Risk", value: 68, grade: null },
    { label: "Evidence", value: 79, grade: "A" },
    { label: "Momentum 12M", value: null, display: "+15.2%" },
  ],

  keyMetrics: [
    { label: "Fwd P/E", value: "29.8x" },
    { label: "EV/EBITDA", value: "22.1x" },
    { label: "FCF Yield", value: "3.4%" },
    { label: "Mkt Cap", value: "$3.47T" },
    { label: "Beta", value: "1.24" },
    { label: "52w High", value: "$259.28" },
    { label: "52w Low", value: "$169.21" },
    { label: "Div Yield", value: "0.5%" },
  ],

  signals: [
    { label: "Earnings accrual", value: "CFO/NI 1.18x", detail: "Cash earnings exceed reported", positive: true },
    { label: "Interest coverage", value: "42.3x", detail: "Fortress balance sheet", positive: true },
    { label: "Forward EPS growth", value: "+8.4% YoY", detail: "Consensus estimate revision", positive: true },
    { label: "Price momentum", value: "RSI 58", detail: "Golden cross confirmed Nov 2025", positive: true },
    { label: "Analyst revisions", value: "Net +6", detail: "12 upgrades / 6 downgrades, last 90d", positive: true },
    { label: "Insider sentiment", value: "MSPR 0.38", detail: "Mixed — scheduled 10b5-1 sales only", positive: null },
    { label: "Short interest", value: "0.77% float", detail: "Minimal bearish conviction", positive: true },
    { label: "Earnings beat rate", value: "78%", detail: "Beat EPS in 7 of last 9 quarters", positive: true },
  ],

  evidence: [
    {
      source: "10-K FY2025",
      quote:
        '"Services net sales increased 13% year-over-year to $96.2 billion, reflecting growth across all geographic segments and services categories, led by advertising, the App Store, and cloud services."',
      insight:
        "Services is now 23% of revenue. At 74.9% gross margin vs 38.2% hardware, each incremental Services dollar is worth 2x a hardware dollar.",
    },
    {
      source: "Q1 FY2026 Earnings Call",
      quote:
        '"We are seeing meaningfully higher upgrade rates in iPhone 16 Pro and Pro Max compared to iPhone 15 Pro and Pro Max over the same period. We\'re very bullish on the pipeline for Apple Intelligence features."',
      insight:
        "Pro upgrade acceleration is the leading indicator for ASP expansion. Pro models carry $200–400 higher ASP than standard.",
    },
    {
      source: "DEF 14A FY2025",
      quote:
        '"The Company repurchased $94.8 billion of its common stock during fiscal 2025, reducing the number of diluted shares outstanding by approximately 3.2%."',
      insight:
        "At this pace, Apple retires ~28% of current float in 10 years — structural per-share compounding independent of revenue growth.",
    },
  ],

  forensic: {
    beneishM: -3.84,
    beneishLabel: "Clean",
    beneishDesc: "Well below −2.22 manipulation threshold",
    piotroskiF: 8,
    piotroskiLabel: "Strong",
    piotroskiDesc: "Marks 8 of 9 financial health criteria",
  },

  monitoring: {
    falsifier:
      "The bull thesis fails if Services gross margin compresses below 70% OR China revenue falls more than 20% YoY — either event eliminates the premium valuation case.",
    triggers: [
      "China revenue goes negative YoY for 2+ consecutive quarters",
      "Services growth decelerates below 10% TTM",
      "EU DMA enforcement reduces App Store revenue sharing",
      "DOJ ruling on Google search deal eliminates $20B revenue stream",
    ],
  },
};

// ─── Helpers ──────────────────────────────────────────────────────────────────

function convictionBar(pct: number) {
  const color = pct >= 70 ? "var(--tone-good)" : pct >= 50 ? "var(--tone-warn)" : "var(--tone-bad)";
  const label = pct >= 75 ? "Very High" : pct >= 60 ? "High" : pct >= 40 ? "Moderate" : "Low";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 6 }}>
      <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
        <div style={{ width: `${pct}%`, background: color, height: "100%", borderRadius: 6 }} />
      </div>
      <div style={{ fontSize: "1.1rem", fontWeight: 700, color, minWidth: 36, textAlign: "right" }}>{pct}</div>
      <div style={{ fontSize: "0.72rem", color, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", minWidth: 64 }}>{label}</div>
    </div>
  );
}

function scoreColor(v: number) {
  if (v >= 70) return "var(--tone-good)";
  if (v >= 50) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

// ─── Sub-components ───────────────────────────────────────────────────────────

function ScenarioCard({ s }: { s: (typeof DEMO_DATA.scenarios)[number] }) {
  const isBull = s.label === "Bull";
  const isBear = s.label === "Bear";
  const color = isBull ? "var(--tone-good)" : isBear ? "var(--tone-bad)" : "var(--accent)";
  const returnStr = s.returnPct > 0 ? `+${s.returnPct}%` : `${s.returnPct}%`;
  return (
    <div className="demoScenarioCard" style={{ borderTop: `3px solid ${color}` }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
        <div>
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", letterSpacing: "0.1em", textTransform: "uppercase", fontWeight: 600 }}>{s.label}</div>
          <div style={{ fontSize: "1.5rem", fontWeight: 700, color, marginTop: 2 }}>${s.price}</div>
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Return</div>
          <div style={{ fontSize: "1.1rem", fontWeight: 700, color }}>{returnStr}</div>
        </div>
      </div>
      <div style={{ marginBottom: 8 }}>
        <span style={{ display: "inline-block", background: `${color}18`, color, border: `1px solid ${color}40`, borderRadius: 12, padding: "2px 10px", fontSize: "0.75rem", fontWeight: 600 }}>
          {s.weight}% probability
        </span>
      </div>
      <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.55 }}>{s.trigger}</div>
    </div>
  );
}

function SignalRow({ s }: { s: (typeof DEMO_DATA.signals)[number] }) {
  const valColor = s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--muted)";
  const dot = s.positive === true ? "●" : s.positive === false ? "●" : "○";
  return (
    <div className="demoSignalRow">
      <div>
        <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{s.label}</div>
        <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 1 }}>{s.detail}</div>
      </div>
      <div style={{ textAlign: "right", display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
        <span style={{ fontSize: "0.84rem", fontWeight: 600, color: valColor }}>{s.value}</span>
        <span style={{ fontSize: "0.65rem", color: valColor }}>{dot}</span>
      </div>
    </div>
  );
}

function EvidenceQuote({ e }: { e: (typeof DEMO_DATA.evidence)[number] }) {
  return (
    <div className="demoEvidenceBlock">
      <div style={{ fontSize: "0.72rem", color: "var(--accent)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 8 }}>
        {e.source}
      </div>
      <blockquote style={{ margin: "0 0 10px", padding: "0 0 0 14px", borderLeft: "3px solid rgba(10,132,255,0.4)", fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.65, fontStyle: "italic" }}>
        {e.quote}
      </blockquote>
      <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
        <span style={{ color: "var(--tone-good)", fontSize: "0.75rem", fontWeight: 700, marginTop: 1, flexShrink: 0 }}>WHY IT MATTERS</span>
        <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{e.insight}</span>
      </div>
    </div>
  );
}

// ─── Main component ───────────────────────────────────────────────────────────

export default function DemoPage() {
  const d = DEMO_DATA;

  return (
    <>
      <style>{`
        .demoPage { min-height: 100vh; font-family: var(--sans); color: var(--text); }
        .demoNav { display: flex; align-items: center; justify-content: space-between; padding: 16px 24px; border-bottom: 1px solid var(--border-soft); max-width: 960px; margin: 0 auto; }
        .demoNavBrand { font-size: 1.1rem; font-weight: 700; color: var(--text); text-decoration: none; letter-spacing: -0.01em; }
        .demoNavLinks { display: flex; gap: 8px; align-items: center; }
        .demoNavLink { font-size: 13px; font-weight: 500; color: var(--muted); text-decoration: none; padding: 0 4px; }
        .demoNavLink:hover { color: var(--text); }
        .demoNavCta { font-size: 13px; font-weight: 700; color: white; background: var(--accent); text-decoration: none; padding: 8px 18px; border-radius: 8px; }
        .demoHero { text-align: center; padding: 44px 24px 28px; max-width: 720px; margin: 0 auto; }
        .demoBadge { display: inline-block; background: rgba(10,132,255,0.15); color: var(--accent); border: 1px solid rgba(10,132,255,0.3); border-radius: 20px; padding: 4px 14px; font-size: 0.75rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; margin-bottom: 14px; }
        .demoHeadline { font-size: clamp(1.5rem, 3vw, 2rem); font-weight: 700; letter-spacing: -0.02em; margin: 0 0 8px; line-height: 1.25; }
        .demoSubhead { font-size: 0.92rem; color: var(--muted); line-height: 1.6; margin: 0 auto; max-width: 480px; }
        .demoContent { max-width: 960px; margin: 0 auto; padding: 0 20px 60px; display: grid; gap: 14px; }
        .demoCard { background: var(--card); border: 1px solid var(--border-soft); border-radius: 14px; padding: 22px 24px; }
        .demoCardTitle { font-size: 0.7rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); font-weight: 600; margin-bottom: 14px; }
        .demoGrid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
        .demoGrid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
        .demoScoreGrid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
        .demoMetricGrid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
        .demoScoreCell { background: rgba(255,255,255,0.04); border-radius: 10px; padding: 12px 14px; text-align: center; }
        .demoMetricCell { background: rgba(255,255,255,0.04); border-radius: 10px; padding: 12px 14px; text-align: center; }
        .demoScenarioCard { background: rgba(255,255,255,0.04); border-radius: 12px; padding: 18px; }
        .demoSignalRow { display: flex; align-items: center; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid var(--border-soft); }
        .demoSignalRow:last-child { border-bottom: none; }
        .demoEvidenceBlock { padding: 16px 0; border-bottom: 1px solid var(--border-soft); }
        .demoEvidenceBlock:last-child { border-bottom: none; padding-bottom: 0; }
        .demoBullBearGrid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
        .demoBullBearCard { background: rgba(255,255,255,0.04); border-radius: 10px; padding: 12px 14px; }
        .demoMonitorTrigger { display: flex; gap: 8px; align-items: flex-start; padding: 7px 0; border-bottom: 1px solid var(--border-soft); }
        .demoMonitorTrigger:last-child { border-bottom: none; }
        .demoCta { background: linear-gradient(135deg, rgba(10,132,255,0.12), rgba(10,132,255,0.05)); border: 1px solid rgba(10,132,255,0.25); border-radius: 16px; padding: 32px 28px; text-align: center; max-width: 960px; margin: 0 auto 60px; }
        .demoCtaTitle { font-size: 1.3rem; font-weight: 700; margin-bottom: 10px; letter-spacing: -0.01em; }
        .demoCtaSub { font-size: 0.9rem; color: var(--muted); margin-bottom: 22px; line-height: 1.6; }
        .demoCtaBtn { display: inline-block; background: var(--accent); color: white; padding: 13px 32px; border-radius: 10px; font-size: 0.95rem; font-weight: 600; text-decoration: none; transition: opacity 0.15s; }
        .demoCtaBtn:hover { opacity: 0.88; }
        .demoDisclaimer { font-size: 0.72rem; color: rgba(166,176,192,0.45); max-width: 680px; margin: 0 auto 40px; padding: 0 20px; text-align: center; line-height: 1.5; }
        @media (max-width: 700px) {
          .demoGrid2, .demoGrid3, .demoBullBearGrid { grid-template-columns: 1fr; }
          .demoScoreGrid { grid-template-columns: repeat(2, 1fr); }
          .demoMetricGrid { grid-template-columns: repeat(2, 1fr); }
          .demoNav { padding: 14px 16px; }
          .demoContent { padding: 0 12px 48px; }
          .demoCta { margin: 0 12px 48px; }
        }
      `}</style>

      <div className="demoPage">
        {/* Nav */}
        <nav className="demoNav">
          <a href="/" className="demoNavBrand">Onyx</a>
          <div className="demoNavLinks">
            <a href="/pricing" className="demoNavLink">Pricing</a>
            <a href="/login" className="demoNavLink">Sign in</a>
            <a href="/login?mode=signup" className="demoNavCta">Get started</a>
          </div>
        </nav>

        {/* Hero */}
        <div className="demoHero">
          <div className="demoBadge">Sample Research Report</div>
          <h1 className="demoHeadline">
            Institutional-grade research on{" "}
            <span style={{ color: "var(--accent)" }}>Apple (AAPL)</span>
          </h1>
          <p className="demoSubhead">
            This is an example of how Onyx analyses every stock in your portfolio — full thesis, scenarios, forensic checks, and monitoring conditions.
          </p>
        </div>

        <div className="demoContent">

          {/* ── Section 1: Stock Header ─────────────────────────────────────── */}
          <div className="demoCard">
            <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "flex-start", justifyContent: "space-between" }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 6 }}>
                  <div style={{ fontSize: "1.6rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{d.name}</div>
                  <div style={{ fontSize: "0.85rem", color: "var(--muted)", fontWeight: 500 }}>{d.symbol}</div>
                </div>
                <div style={{ fontSize: "2.2rem", fontWeight: 700, letterSpacing: "-0.03em", marginBottom: 8 }}>
                  ${d.price.toFixed(2)}
                </div>
                <div style={{ display: "inline-flex", padding: "6px 20px", borderRadius: 20, background: "rgba(52,199,89,0.18)", border: "1px solid rgba(52,199,89,0.4)", color: "var(--tone-good)", fontSize: "1rem", fontWeight: 700, letterSpacing: "0.04em" }}>
                  {d.view}
                </div>
              </div>
              <div style={{ minWidth: 220 }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6, letterSpacing: "0.08em", textTransform: "uppercase", fontWeight: 600 }}>Conviction score</div>
                {convictionBar(d.conviction)}
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginTop: 16 }}>
                  {[
                    { label: "Bear", val: `$${d.targetBear}`, color: "var(--tone-bad)" },
                    { label: "Base", val: `$${d.targetBase}`, color: "var(--accent)" },
                    { label: "Bull", val: `$${d.targetBull}`, color: "var(--tone-good)" },
                  ].map((t) => (
                    <div key={t.label} style={{ textAlign: "center" }}>
                      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 2 }}>{t.label}</div>
                      <div style={{ fontSize: "0.95rem", fontWeight: 700, color: t.color }}>{t.val}</div>
                    </div>
                  ))}
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", textAlign: "center", marginTop: 8 }}>
                  Upside to base: <span style={{ color: "var(--tone-good)", fontWeight: 600 }}>+{d.upsidePct}%</span>
                  {"  ·  "}
                  Margin of safety: <span style={{ color: "var(--text)", fontWeight: 500 }}>{d.marginOfSafety}%</span>
                </div>
              </div>
            </div>
          </div>

          {/* ── Section 2: Investment Thesis ────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Investment thesis</div>
            <p style={{ fontSize: "0.91rem", lineHeight: 1.7, color: "var(--text)", margin: "0 0 16px" }}>
              {d.thesis}
            </p>
            <div style={{ padding: "12px 16px", background: "rgba(10,132,255,0.07)", borderRadius: 10, border: "1px solid rgba(10,132,255,0.18)" }}>
              <div style={{ fontSize: "0.7rem", color: "var(--accent)", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 5 }}>Why now</div>
              <div style={{ fontSize: "0.87rem", color: "var(--text)", lineHeight: 1.6 }}>{d.whyNow}</div>
            </div>
          </div>

          {/* ── Section 3: Scenarios ────────────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Price scenarios</div>
            <div className="demoGrid3">
              {d.scenarios.map((s) => <ScenarioCard key={s.label} s={s} />)}
            </div>
          </div>

          {/* ── Section 4: Bull & Bear Cases ────────────────────────────────── */}
          <div className="demoBullBearGrid">
            <div className="demoCard">
              <div className="demoCardTitle" style={{ color: "var(--tone-good)" }}>Bull case — 4 catalysts</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {d.bullCases.map((c, i) => (
                  <div key={i} className="demoBullBearCard">
                    <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-good)", fontSize: "0.75rem", marginTop: 2, flexShrink: 0 }}>▲</span>
                      <div>
                        <div style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
            <div className="demoCard">
              <div className="demoCardTitle" style={{ color: "var(--tone-bad)" }}>Bear case — 4 red flags</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {d.bearCases.map((c, i) => (
                  <div key={i} className="demoBullBearCard">
                    <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-bad)", fontSize: "0.75rem", marginTop: 2, flexShrink: 0 }}>▼</span>
                      <div>
                        <div style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* ── Section 5: Scorecard ────────────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Research scorecard</div>
            <div className="demoScoreGrid">
              {d.scorecard.map((s) => {
                const display = s.display ?? (s.value !== null ? String(s.value) : "—");
                const color = s.value !== null ? scoreColor(s.value) : "var(--tone-good)";
                return (
                  <div key={s.label} className="demoScoreCell">
                    <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 6, letterSpacing: "0.05em" }}>{s.label}</div>
                    <div style={{ fontSize: "1.5rem", fontWeight: 700, color }}>
                      {display}
                      {s.grade && <span style={{ fontSize: "0.75rem", marginLeft: 3, opacity: 0.8 }}>{s.grade}</span>}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* ── Section 6: Key Metrics ──────────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Key metrics</div>
            <div className="demoMetricGrid">
              {d.keyMetrics.map((m) => (
                <div key={m.label} className="demoMetricCell">
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 4 }}>{m.label}</div>
                  <div style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)" }}>{m.value}</div>
                </div>
              ))}
            </div>
          </div>

          {/* ── Section 7: Financial Signals ────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Financial signals</div>
            {d.signals.map((s) => <SignalRow key={s.label} s={s} />)}
          </div>

          {/* ── Section 8: Supporting Evidence ──────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Supporting evidence — SEC filings</div>
            {d.evidence.map((e) => <EvidenceQuote key={e.source} e={e} />)}
          </div>

          {/* ── Section 9: Forensic Health ──────────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Forensic health check</div>
            <div className="demoGrid2">
              <div style={{ padding: "14px 16px", background: "rgba(52,199,89,0.06)", border: "1px solid rgba(52,199,89,0.2)", borderRadius: 10 }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Beneish M-Score</div>
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 10 }}>Earnings manipulation detector · &lt;−2.22 = clean</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <div style={{ fontSize: "2rem", fontWeight: 700, color: "var(--tone-good)" }}>{d.forensic.beneishM}</div>
                  <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--tone-good)" }}>{d.forensic.beneishLabel}</div>
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 4 }}>{d.forensic.beneishDesc}</div>
              </div>
              <div style={{ padding: "14px 16px", background: "rgba(52,199,89,0.06)", border: "1px solid rgba(52,199,89,0.2)", borderRadius: 10 }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Piotroski F-Score</div>
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 10 }}>Financial strength (0–9) · ≥7 = strong</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <div style={{ fontSize: "2rem", fontWeight: 700, color: "var(--tone-good)" }}>{d.forensic.piotroskiF}/9</div>
                  <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--tone-good)" }}>{d.forensic.piotroskiLabel}</div>
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 4 }}>{d.forensic.piotroskiDesc}</div>
              </div>
            </div>
          </div>

          {/* ── Section 10: Thesis Monitoring ───────────────────────────────── */}
          <div className="demoCard">
            <div className="demoCardTitle">Thesis monitoring</div>
            <div style={{ padding: "12px 16px", background: "rgba(255,159,10,0.08)", border: "1px solid rgba(255,159,10,0.25)", borderRadius: 10, marginBottom: 16 }}>
              <div style={{ fontSize: "0.7rem", color: "var(--tone-warn)", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 6 }}>Falsifier condition</div>
              <div style={{ fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.6 }}>{d.monitoring.falsifier}</div>
            </div>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 8 }}>Monitoring triggers</div>
            {d.monitoring.triggers.map((t, i) => (
              <div key={i} className="demoMonitorTrigger">
                <span style={{ color: "var(--muted)", fontSize: "0.75rem", marginTop: 2 }}>◦</span>
                <span style={{ fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 }}>{t}</span>
              </div>
            ))}
          </div>

        </div>

        {/* CTA */}
        <div style={{ padding: "0 20px" }}>
          <div className="demoCta">
            <div className="demoCtaTitle">Analyse your own portfolio</div>
            <div className="demoCtaSub">
              Get this level of research for every stock you own — conviction scores, forensic checks,
              thesis updates, scenarios, and earnings previews. All personalised to your holdings.
            </div>
            <a href="/onboarding" className="demoCtaBtn">Analyse my portfolio →</a>
            <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 12 }}>
              Already have an account?{" "}
              <a href="/login" style={{ color: "var(--accent)", textDecoration: "none" }}>Sign in</a>
            </div>
          </div>
        </div>

        {/* Disclaimer */}
        <div className="demoDisclaimer">
          This is AI-generated investment research for informational purposes only. Not financial advice.
          Past analytical outputs do not guarantee future investment returns. All investment decisions
          involve risk, including possible loss of principal.
        </div>

        {/* Footer */}
        <div style={{ textAlign: "center", padding: "12px 0 24px", fontSize: 12, color: "#475569" }}>
          <a href="/" style={{ color: "#475569", textDecoration: "none", marginRight: 16 }}>Home</a>
          <a href="/pricing" style={{ color: "#475569", textDecoration: "none", marginRight: 16 }}>Pricing</a>
          <a href="/privacy" style={{ color: "#475569", textDecoration: "none" }}>Privacy</a>
        </div>
      </div>
    </>
  );
}
