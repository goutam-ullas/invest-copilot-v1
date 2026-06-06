import { FaqAccordion, HashScroller, MobileMenuToggle } from "./LandingInteractive";

const FAQS = [
  { q: "Can I import my existing portfolio?", a: "Yes - connect via SnapTrade (Fidelity, Vanguard, Schwab, IBKR, Robinhood, and more), or upload a CSV or screenshot. All your accounts merge into one unified portfolio so Dawo can analyze your full picture." },
  { q: "Will Dawo tell me what stocks to buy?", a: "Dawo doesn't hand you buy/sell signals. It gives you evidence-trailed research views - valuation, scenarios, forensic checks, and a conviction score - on any stock you research or screen for, and on every holding you own. It shows the math and the conditions that would change the call. You decide what to do." },
  { q: "What kind of analysis does Dawo run?", a: "Earnings quality and accounting checks, valuation models (cash flow, peer comparisons, growth expectations), risk analytics (downside risk, correlation, volatility), Wall Street analyst consensus, and management sentiment from SEC filings. Each stock gets a scenario-anchored research view with the conditions that hold or change it." },
  { q: "How accurate is Dawo's analysis?", a: "Dawo publishes scenario-anchored research, not predictions. Every research view passes 56 validation metrics across 16 academic frameworks. Markets are noisy; our targets are conditional on specific assumptions you can see and disagree with." },
  { q: "Where does Dawo get its data?", a: "SEC EDGAR for financial statements and insider filings, plus tier-1 market data and consensus feeds for price history, analyst estimates, and ratings. AI analysis runs on Anthropic Claude as the primary reasoning model. Every data point is traceable to its source." },
  { q: "Can I use Dawo with index funds / ETFs?", a: "Yes. Dawo analyzes equity ETFs (like QQQ, VOO, SPY) with full research views including expense ratios, tracking error, and holdings overlap. Bond, cash, and alternative ETFs get rule-based assessments." },
  { q: "Is my portfolio data used to train AI models?", a: "No — and we contractually require the same of every model provider we use. Your portfolio data is sent only to produce your analysis, encrypted in transit, and isolated per account. We don’t sell data or run ads." },
  { q: "How is Dawo different from asking ChatGPT about stocks?", a: "ChatGPT generates answers from training data. Dawo activates a full research stack — live SEC filings, valuation models, forensic accounting checks, options signals, and stress tests. You get a conviction score and an evidence trail, not a plausible-sounding paragraph." },
];

const FEATURES = [
  { label: "Portfolio diagnosis", desc: "Concentration, risk, factor tilts, what’s working and what’s not" },
  { label: "Stock deep dive", desc: "DCF valuation, bull/base/bear scenarios, forensic quality, peer comparison" },
  { label: "Stress testing", desc: "2008 crash, 2020 COVID, rate shock, tech crash — on YOUR positions" },
  { label: "Ideas screening", desc: "Natural language: “undervalued tech with high quality and momentum”" },
  { label: "Options signals", desc: "IV surface, dealer gamma positioning, put/call skew, unusual flow" },
  { label: "Sector & macro", desc: "Sector scorecard, macro regime, rotation signals, rate impact" },
  { label: "Position sizing", desc: "What-if rebalancing with concentration impact and risk math" },
  { label: "Interactive models", desc: "Click any assumption → slider → fair value updates instantly" },
];

const TRUST = [
  { icon: "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z", label: "We analyze, never train" },
  { icon: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z", label: "Encrypted end-to-end" },
  { icon: "M18.364 18.364A9 9 0 005.636 5.636m12.728 12.728A9 9 0 015.636 5.636m12.728 12.728L5.636 5.636", label: "No ads, ever" },
  { icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: "Transparent methodology" },
  { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2", label: "SEC filing sourced" },
  { icon: "M3.055 11H5a2 2 0 012 2v1a2 2 0 002 2 2 2 0 012 2v2.945M8 3.935V5.5A2.5 2.5 0 0010.5 8h.5a2 2 0 012 2 2 2 0 104 0 2 2 0 012-2h1.064M15 20.488V18a2 2 0 012-2h3.064", label: "Read-only broker access" },
];

export function LandingPage() {
  return (
    <div style={{ background: "#0A0A0F", color: "#E8E8ED", minHeight: "100vh" }}>
      <HashScroller />

      {/* ─── Nav ─── */}
      <nav style={{
        display: "flex", alignItems: "center", justifyContent: "space-between",
        padding: "16px 24px", maxWidth: 1100, margin: "0 auto",
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontSize: "1.2rem", fontWeight: 700 }}>Dawo</span>
          <span style={{ fontSize: "0.58rem", fontWeight: 700, padding: "2px 6px", borderRadius: 4, background: "rgba(26,143,212,0.15)", color: "#1A8FD4", letterSpacing: "0.06em" }}>BETA</span>
        </div>
        <div className="landingNavLinks">
          <a href="#features" style={navLink}>Features</a>
          <a href="#how" style={navLink}>How it works</a>
          <a href="#faq" style={navLink}>FAQ</a>
          <a href="/login" style={navLink}>Sign in</a>
          <a href="/signup" style={ctaSmall}>Get started free</a>
        </div>
        <MobileMenuToggle />
      </nav>

      {/* ─── Hero ─── */}
      <section style={{ textAlign: "center", padding: "80px 24px 40px", maxWidth: 800, margin: "0 auto" }}>
        <h1 style={{ fontSize: "clamp(2rem, 5vw, 3.2rem)", fontWeight: 700, lineHeight: 1.15, margin: "0 0 20px", color: "#E8E8ED" }}>
          The Bloomberg terminal<br />
          <span style={{ color: "#1A8FD4" }}>that talks to you.</span>
        </h1>
        <p style={{ fontSize: "1.05rem", color: "#8B8B96", lineHeight: 1.6, maxWidth: 560, margin: "0 auto 32px" }}>
          Institutional-grade equity research powered by AI. Type a question. Get analysis backed by real data, real models, and your real portfolio.
        </p>
        <div style={{ display: "flex", gap: 12, justifyContent: "center", flexWrap: "wrap" }}>
          <a href="/demo" style={ctaPrimary}>Try demo</a>
          <a href="/signup" style={ctaSecondary}>Get started free</a>
        </div>
        <p style={{ fontSize: "0.78rem", color: "#555", marginTop: 16 }}>Free during beta · No credit card required</p>
      </section>

      {/* ─── Product screenshot ─── */}
      <section style={{ padding: "0 24px 80px", maxWidth: 1100, margin: "0 auto" }}>
        <div style={{
          background: "#16161E", border: "1px solid #1a1a1a", borderRadius: 12,
          padding: 4, boxShadow: "0 24px 80px rgba(0,0,0,0.4)",
        }}>
          <div style={{
            background: "#111", borderRadius: 8, padding: "40px 32px",
            textAlign: "center", color: "#444", fontSize: "0.88rem", minHeight: 320,
            display: "flex", alignItems: "center", justifyContent: "center",
          }}>
            Terminal on the left. Research on the right. Everything interactive.
            <br /><br />
            <span style={{ fontSize: "0.72rem", color: "#333" }}>[ Product screenshot — replace with actual app screenshot ]</span>
          </div>
        </div>
      </section>

      {/* ─── Three capabilities ─── */}
      <section style={{ padding: "0 24px 80px", maxWidth: 1100, margin: "0 auto" }}>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 16 }}>
          <CapabilityCard
            title="Talk to Dawo"
            lines={[
              "Ask anything in plain English.",
              { code: "/dcf AAPL" }, { text: " runs a DCF model." },
              { code: "/stress" }, { text: " crash-tests your portfolio." },
              "20 slash commands. Or just type."
            ]}
          />
          <CapabilityCard
            title="Every number is clickable"
            lines={[
              "Click a P/E → see history, peers, edit.",
              "Drag a growth slider → fair value updates instantly.",
              "Every assumption is editable. Every chart responds."
            ]}
          />
          <CapabilityCard
            title="Your portfolio knows you"
            lines={[
              "“How am I positioned for a recession?”",
              "gets a real stress test with YOUR holdings,",
              "YOUR weights, YOUR correlations.",
              "Not generic advice. Your numbers."
            ]}
          />
        </div>
      </section>

      {/* ─── What you can do ─── */}
      <section id="features" style={{ padding: "0 24px 80px", maxWidth: 800, margin: "0 auto" }}>
        <h2 style={sectionTitle}>What you can do</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {FEATURES.map(f => (
            <div key={f.label} style={{ display: "flex", gap: 12, alignItems: "baseline" }}>
              <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "#E8E8ED", minWidth: 160, flexShrink: 0 }}>{f.label}</span>
              <span style={{ fontSize: "0.82rem", color: "#8B8B96" }}>{f.desc}</span>
            </div>
          ))}
        </div>
      </section>

      {/* ─── How it works ─── */}
      <section id="how" style={{ padding: "0 24px 80px", maxWidth: 800, margin: "0 auto" }}>
        <h2 style={sectionTitle}>How it works</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          {[
            { n: "1", title: "Import your portfolio", desc: "CSV, screenshot, or connect your broker. All accounts merge into one view." },
            { n: "2", title: "Ask Dawo anything", desc: "Type a question or type / to see all 20 commands. Deep dive, stress test, screen, compare." },
            { n: "3", title: "Get real analysis", desc: "100+ engines, SEC filings, valuation models. Every number sourced. Every assumption editable." },
          ].map(s => (
            <div key={s.n} style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
              <span style={{ fontSize: "1.2rem", fontWeight: 700, color: "#1A8FD4", flexShrink: 0, width: 28 }}>{s.n}</span>
              <div>
                <div style={{ fontSize: "0.92rem", fontWeight: 600, color: "#E8E8ED" }}>{s.title}</div>
                <div style={{ fontSize: "0.82rem", color: "#8B8B96", marginTop: 4 }}>{s.desc}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* ─── Trust ─── */}
      <section style={{ padding: "0 24px 80px", maxWidth: 800, margin: "0 auto" }}>
        <h2 style={sectionTitle}>Your data, your control</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 12 }}>
          {TRUST.map(t => (
            <div key={t.label} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, padding: "12px 8px", textAlign: "center" }}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#8B8B96" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                <path d={t.icon} />
              </svg>
              <span style={{ fontSize: "0.72rem", color: "#8B8B96", fontWeight: 500 }}>{t.label}</span>
            </div>
          ))}
        </div>
      </section>

      {/* ─── Final CTA ─── */}
      <section style={{ textAlign: "center", padding: "0 24px 80px" }}>
        <h2 style={{ fontSize: "1.6rem", fontWeight: 700, color: "#E8E8ED", marginBottom: 24 }}>See it on your portfolio.</h2>
        <div style={{ display: "flex", gap: 12, justifyContent: "center", flexWrap: "wrap" }}>
          <a href="/demo" style={ctaPrimary}>Try demo</a>
          <a href="/signup" style={ctaSecondary}>Get started free</a>
        </div>
      </section>

      {/* ─── FAQ ─── */}
      <section id="faq" style={{ padding: "0 24px 80px", maxWidth: 800, margin: "0 auto" }}>
        <h2 style={sectionTitle}>Questions</h2>
        <FaqAccordion faqs={FAQS} />
      </section>

      {/* ─── Footer ─── */}
      <footer style={{ borderTop: "1px solid #1a1a1a", padding: "24px", textAlign: "center" }}>
        <p style={{ fontSize: "0.68rem", color: "#555", maxWidth: 600, margin: "0 auto", lineHeight: 1.6 }}>
          Dawo publishes investment research. It does not provide personalized investment advice.
          Investment decisions are yours. Past performance does not guarantee future results.
        </p>
        <p style={{ fontSize: "0.62rem", color: "#333", marginTop: 12 }}>&copy; 2026 Dawo. All rights reserved.</p>
      </footer>
    </div>
  );
}

/* ─── Sub-components ─── */

function CapabilityCard({ title, lines }: { title: string; lines: (string | { code: string } | { text: string })[] }) {
  return (
    <div style={{
      background: "#16161E", border: "1px solid #1a1a1a", borderRadius: 10,
      padding: "24px 20px", display: "flex", flexDirection: "column", gap: 12,
    }}>
      <h3 style={{ fontSize: "0.92rem", fontWeight: 700, color: "#E8E8ED", margin: 0 }}>{title}</h3>
      <div style={{ fontSize: "0.82rem", color: "#8B8B96", lineHeight: 1.6 }}>
        {lines.map((l, i) => {
          if (typeof l === "string") return <span key={i}>{l}<br /></span>;
          if ("code" in l) return <code key={i} style={{ fontFamily: "monospace", color: "#1A8FD4", fontSize: "0.82rem" }}>{l.code}</code>;
          if ("text" in l) return <span key={i}>{l.text}<br /></span>;
          return null;
        })}
      </div>
    </div>
  );
}

/* ─── Styles ─── */

const navLink: React.CSSProperties = {
  fontSize: "0.82rem", color: "#8B8B96", textDecoration: "none", fontWeight: 500,
};
const ctaSmall: React.CSSProperties = {
  fontSize: "0.78rem", fontWeight: 600, color: "#fff", background: "#1A8FD4",
  padding: "6px 16px", borderRadius: 6, textDecoration: "none",
};
const ctaPrimary: React.CSSProperties = {
  fontSize: "0.92rem", fontWeight: 600, color: "#fff", background: "#1A8FD4",
  padding: "10px 28px", borderRadius: 8, textDecoration: "none",
  display: "inline-block",
};
const ctaSecondary: React.CSSProperties = {
  fontSize: "0.92rem", fontWeight: 600, color: "#E8E8ED", background: "transparent",
  padding: "10px 28px", borderRadius: 8, textDecoration: "none",
  border: "1px solid #333", display: "inline-block",
};
const sectionTitle: React.CSSProperties = {
  fontSize: "1.1rem", fontWeight: 700, color: "#E8E8ED", marginBottom: 24,
  letterSpacing: "-0.01em",
};
