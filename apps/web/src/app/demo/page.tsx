"use client";

import { useEffect, useState } from "react";
import { stockDemo } from "@/lib/client";
import type { AnalystResearch } from "@/lib/types";

// ─── Helpers ──────────────────────────────────────────────────────────────────

function viewLabel(view: string | null | undefined): string {
  if (!view) return "—";
  const v = view.toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "BUY";
  if (v === "NEGATIVE" || v === "SELL") return "SELL";
  return "HOLD";
}

function viewColor(view: string | null | undefined): string {
  const v = viewLabel(view);
  if (v === "BUY") return "var(--tone-good)";
  if (v === "SELL") return "var(--tone-bad)";
  return "var(--tone-warn)";
}

function convictionBar(conviction: number | null | undefined) {
  const pct = conviction ?? 0;
  const color = pct >= 70 ? "var(--tone-good)" : pct >= 50 ? "var(--tone-warn)" : "var(--tone-bad)";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 6 }}>
      <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
        <div style={{ width: `${pct}%`, background: color, height: "100%", borderRadius: 6, transition: "width 0.6s ease" }} />
      </div>
      <div style={{ fontSize: "1.15rem", fontWeight: 700, color, minWidth: 36, textAlign: "right" }}>{pct}</div>
    </div>
  );
}

function scoreToHealth(score: number | null | undefined): { label: string; color: string; desc: string } {
  if (score == null) return { label: "Unknown", color: "var(--muted)", desc: "No data" };
  if (score >= 7) return { label: "Strong", color: "var(--tone-good)", desc: "Low manipulation risk" };
  if (score >= 5) return { label: "Moderate", color: "var(--tone-warn)", desc: "Some caution warranted" };
  return { label: "Weak", color: "var(--tone-bad)", desc: "Elevated risk signals" };
}

function beneishLabel(m: number | null | undefined, flag: boolean | null | undefined): { label: string; color: string } {
  if (m == null) return { label: "N/A", color: "var(--muted)" };
  if (flag) return { label: "Flagged", color: "var(--tone-bad)" };
  return { label: "Clean", color: "var(--tone-good)" };
}

type SignalEntry = { key: string; label: string; value: string | null; positive: boolean | null };

function extractSignals(research: AnalystResearch): SignalEntry[] {
  const out: SignalEntry[] = [];
  const cl = research.checklist_json ?? {};

  if (research.upside_pct != null) {
    out.push({
      key: "upside",
      label: "Upside to target",
      value: `${research.upside_pct > 0 ? "+" : ""}${research.upside_pct.toFixed(1)}%`,
      positive: research.upside_pct > 5,
    });
  }

  if (typeof cl.revenue_trend === "boolean") {
    out.push({ key: "rev", label: "Revenue trend", value: cl.revenue_trend ? "Improving" : "Declining", positive: cl.revenue_trend });
  }

  if (typeof cl.profitability_or_fcf === "boolean") {
    out.push({ key: "fcf", label: "Free cash flow", value: cl.profitability_or_fcf ? "Positive" : "Negative", positive: cl.profitability_or_fcf });
  }

  if (typeof cl.balance_sheet_risk === "boolean") {
    out.push({ key: "bs", label: "Balance sheet", value: cl.balance_sheet_risk ? "Low risk" : "Elevated risk", positive: cl.balance_sheet_risk });
  }

  // Fill from any extra boolean signals — exclude internal metadata keys
  const INTERNAL_KEYS = new Set([
    "llm_used", "min_evidence", "data_quality", "price_sanity", "action_gate",
    "readiness_gate", "eligibility_gate", "facts_enabled", "valuation_view_guard",
    "price_sanity_detail", "margin_of_safety", "conviction_caps_applied",
    // forensic flags shown separately in Forensic Health section
    "beneish_flag",
  ]);
  for (const [k, v] of Object.entries(cl)) {
    if (out.length >= 3) break;
    if (typeof v === "boolean" && !out.find((s) => s.key === k) && !INTERNAL_KEYS.has(k)) {
      out.push({ key: k, label: k.replace(/_/g, " "), value: v ? "Yes" : "No", positive: v });
    }
  }

  return out.slice(0, 3);
}

// ─── Skeleton ─────────────────────────────────────────────────────────────────

function Skeleton({ w = "100%", h = 16, radius = 6 }: { w?: string; h?: number; radius?: number }) {
  return (
    <div style={{ width: w, height: h, borderRadius: radius, background: "rgba(255,255,255,0.07)", animation: "demoPulse 1.4s ease-in-out infinite" }} />
  );
}

// ─── Main component ───────────────────────────────────────────────────────────

export default function DemoPage() {
  const [research, setResearch] = useState<AnalystResearch | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    stockDemo("AAPL")
      .then((resp) => {
        if (resp?.research) setResearch(resp.research);
        else setError("Analysis not yet available. The system runs nightly — check back soon.");
      })
      .catch((e: any) => {
        const msg: string = e?.message ?? "";
        if (msg.includes("404") || msg.includes("not found")) {
          setError("AAPL analysis is loading — the system runs nightly. Check back soon.");
        } else {
          setError("Unable to load demo. Please try again.");
        }
      })
      .finally(() => setLoading(false));
  }, []);

  const signals = research ? extractSignals(research) : [];
  const forensic = research?.checklist_json ?? {};
  const beneishM: number | null = forensic.beneish_m ?? null;
  const beneishFlag: boolean | null = forensic.beneish_flag ?? null;
  const piotroskiF: number | null = forensic.piotroski_f ?? null;
  const piotroskiHealth = scoreToHealth(piotroskiF);
  const beneishResult = beneishLabel(beneishM, beneishFlag);

  return (
    <>
      <style>{`
        @keyframes demoPulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.45; }
        }
        .demoPage { min-height: 100vh; font-family: var(--sans); color: var(--text); }
        .demoNav { display: flex; align-items: center; justify-content: space-between; padding: 16px 24px; border-bottom: 1px solid var(--border-soft); max-width: 900px; margin: 0 auto; }
        .demoNavBrand { font-size: 1.1rem; font-weight: 700; color: var(--text); text-decoration: none; letter-spacing: -0.01em; }
        .demoNavLinks { display: flex; gap: 8px; align-items: center; }
        .demoHero { text-align: center; padding: 48px 24px 32px; max-width: 680px; margin: 0 auto; }
        .demoBadge { display: inline-block; background: rgba(10,132,255,0.15); color: var(--accent); border: 1px solid rgba(10,132,255,0.3); border-radius: 20px; padding: 4px 14px; font-size: 0.78rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; margin-bottom: 16px; }
        .demoHeadline { font-size: clamp(1.6rem, 3vw, 2.2rem); font-weight: 700; letter-spacing: -0.02em; margin: 0 0 10px; line-height: 1.25; }
        .demoSubhead { font-size: 0.95rem; color: var(--muted); line-height: 1.6; margin: 0 auto; max-width: 480px; }
        .demoContent { max-width: 900px; margin: 0 auto; padding: 0 20px 60px; display: grid; gap: 16px; }
        .demoCard { background: var(--card); border: 1px solid var(--border-soft); border-radius: 14px; padding: 22px 24px; }
        .demoCardTitle { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); font-weight: 600; margin-bottom: 14px; }
        .demoViewBadge { display: inline-block; padding: 6px 18px; border-radius: 20px; font-size: 1rem; font-weight: 700; letter-spacing: 0.04em; }
        .demoSignalRow { display: flex; align-items: center; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--border-soft); }
        .demoSignalRow:last-child { border-bottom: none; }
        .demoSignalLabel { font-size: 0.84rem; color: var(--muted); }
        .demoSignalValue { font-size: 0.84rem; font-weight: 500; }
        .demoForensicRow { display: flex; align-items: center; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid var(--border-soft); }
        .demoForensicRow:last-child { border-bottom: none; }
        .demoForensicLabel { font-size: 0.84rem; color: var(--muted); }
        .demoForensicVal { font-size: 0.84rem; font-weight: 600; }
        .demoForensicDesc { font-size: 0.72rem; color: var(--muted); margin-top: 2px; }
        .demoCta { background: linear-gradient(135deg, rgba(10,132,255,0.12), rgba(10,132,255,0.05)); border: 1px solid rgba(10,132,255,0.25); border-radius: 16px; padding: 32px 28px; text-align: center; max-width: 900px; margin: 0 auto 60px; }
        .demoCtaTitle { font-size: 1.3rem; font-weight: 700; margin-bottom: 10px; letter-spacing: -0.01em; }
        .demoCtaSub { font-size: 0.9rem; color: var(--muted); margin-bottom: 22px; line-height: 1.6; }
        .demoCtaBtn { display: inline-block; background: var(--accent); color: white; padding: 13px 32px; border-radius: 10px; font-size: 0.95rem; font-weight: 600; text-decoration: none; transition: opacity 0.15s; }
        .demoCtaBtn:hover { opacity: 0.88; }
        .demoCtaSecondary { display: inline-block; color: var(--muted); font-size: 0.84rem; margin-top: 12px; }
        .demoCtaSecondary a { color: var(--accent); text-decoration: none; }
        .demoGrid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
        @media (max-width: 640px) {
          .demoGrid2 { grid-template-columns: 1fr; }
          .demoNav { padding: 14px 16px; }
          .demoContent { padding: 0 12px 48px; }
          .demoCta { margin: 0 12px 48px; }
        }
        .demoDisclaimer { font-size: 0.72rem; color: rgba(166,176,192,0.5); max-width: 680px; margin: 0 auto 40px; padding: 0 20px; text-align: center; line-height: 1.5; }
      `}</style>

      <div className="demoPage">
        {/* Nav */}
        <nav className="demoNav">
          <a href="/" className="demoNavBrand">Onyx</a>
          <div className="demoNavLinks">
            <a href="/login" className="btn" style={{ fontSize: 13, padding: "7px 14px" }}>Sign in</a>
            <a href="/login?mode=signup" className="btn btnPrimary" style={{ fontSize: 13, padding: "7px 14px" }}>Get started</a>
          </div>
        </nav>

        {/* Hero */}
        <div className="demoHero">
          <div className="demoBadge">Live Demo</div>
          <h1 className="demoHeadline">
            Institutional-grade research on<br />
            <span style={{ color: "var(--accent)" }}>Apple (AAPL)</span>
          </h1>
          <p className="demoSubhead">
            This is a real AI analyst output — the same research Onyx generates for every stock in your portfolio.
            No login required.
          </p>
        </div>

        {/* Content */}
        <div className="demoContent">

          {/* Error state */}
          {!loading && error && (
            <div className="demoCard" style={{ textAlign: "center", padding: "40px 24px" }}>
              <div style={{ fontSize: "2rem", marginBottom: 12 }}>📊</div>
              <div style={{ fontWeight: 600, marginBottom: 8 }}>Analysis loading</div>
              <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginBottom: 20 }}>{error}</div>
              <a href="/login?mode=signup" className="btn btnPrimary" style={{ fontSize: 13 }}>Start free — get your own portfolio analysed</a>
            </div>
          )}

          {(loading || research) && (
            <>
              {/* Row 1: Conviction + View */}
              <div className="demoGrid2">
                <div className="demoCard">
                  <div className="demoCardTitle">Analyst view</div>
                  {loading ? (
                    <>
                      <Skeleton w="80px" h={32} radius={20} />
                      <div style={{ marginTop: 10 }}><Skeleton w="100%" h={8} radius={6} /></div>
                    </>
                  ) : (
                    <>
                      <div
                        className="demoViewBadge"
                        style={{ background: `${viewColor(research?.view)}22`, color: viewColor(research?.view), border: `1px solid ${viewColor(research?.view)}44` }}
                      >
                        {viewLabel(research?.view)}
                      </div>
                      <div style={{ marginTop: 14 }}>
                        <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 4 }}>Conviction score</div>
                        {convictionBar(research?.conviction)}
                      </div>
                    </>
                  )}
                </div>

                <div className="demoCard">
                  <div className="demoCardTitle">Key signals</div>
                  {loading ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      <Skeleton w="100%" h={14} />
                      <Skeleton w="90%" h={14} />
                      <Skeleton w="80%" h={14} />
                    </div>
                  ) : signals.length > 0 ? (
                    signals.map((s) => (
                      <div className="demoSignalRow" key={s.key}>
                        <span className="demoSignalLabel">{s.label}</span>
                        <span className="demoSignalValue" style={{ color: s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--muted)" }}>
                          {s.value}
                        </span>
                      </div>
                    ))
                  ) : (
                    <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>Signals not available in demo data.</div>
                  )}
                </div>
              </div>

              {/* Thesis summary */}
              <div className="demoCard">
                <div className="demoCardTitle">Analyst thesis</div>
                {loading ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <Skeleton w="100%" h={14} />
                    <Skeleton w="95%" h={14} />
                    <Skeleton w="88%" h={14} />
                    <Skeleton w="92%" h={14} />
                  </div>
                ) : research?.thesis ? (
                  <p style={{ fontSize: "0.9rem", lineHeight: 1.65, color: "var(--text)", margin: 0 }}>
                    {research.thesis}
                  </p>
                ) : (
                  <p style={{ fontSize: "0.84rem", color: "var(--muted)", margin: 0 }}>
                    Thesis not available in demo data. Sign up to see full analyst theses for every stock in your portfolio.
                  </p>
                )}
                {!loading && research?.why_now && (
                  <div style={{ marginTop: 14, padding: "10px 14px", background: "rgba(10,132,255,0.07)", borderRadius: 8, border: "1px solid rgba(10,132,255,0.15)" }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--accent)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 4 }}>Why now</div>
                    <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.55 }}>{research.why_now}</div>
                  </div>
                )}
              </div>

              {/* Forensic health */}
              <div className="demoCard">
                <div className="demoCardTitle">Forensic health check</div>
                {loading ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <Skeleton w="100%" h={14} />
                    <Skeleton w="85%" h={14} />
                  </div>
                ) : (
                  <>
                    <div className="demoForensicRow">
                      <div>
                        <div className="demoForensicLabel">Beneish M-Score</div>
                        <div className="demoForensicDesc">Earnings manipulation detector · &lt;–2.22 = clean</div>
                      </div>
                      <div style={{ textAlign: "right" }}>
                        <div className="demoForensicVal" style={{ color: beneishResult.color }}>{beneishResult.label}</div>
                        {beneishM != null && (
                          <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{beneishM.toFixed(2)}</div>
                        )}
                      </div>
                    </div>
                    <div className="demoForensicRow">
                      <div>
                        <div className="demoForensicLabel">Piotroski F-Score</div>
                        <div className="demoForensicDesc">Financial strength (0–9) · ≥7 = strong</div>
                      </div>
                      <div style={{ textAlign: "right" }}>
                        <div className="demoForensicVal" style={{ color: piotroskiHealth.color }}>{piotroskiHealth.label}</div>
                        {piotroskiF != null && (
                          <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{piotroskiF}/9</div>
                        )}
                      </div>
                    </div>
                    {beneishM == null && piotroskiF == null && (
                      <p style={{ fontSize: "0.84rem", color: "var(--muted)", margin: 0 }}>
                        Forensic scores will appear once the nightly analysis has run. Sign up to get these for every stock you own.
                      </p>
                    )}
                  </>
                )}
              </div>

              {/* Risks — hide analyst fallback/placeholder messages */}
              {!loading && research?.risks && !research.risks.includes("not explicitly extracted") && (
                <div className="demoCard">
                  <div className="demoCardTitle">Key risks</div>
                  <p style={{ fontSize: "0.87rem", lineHeight: 1.65, color: "var(--muted)", margin: 0 }}>
                    {research.risks}
                  </p>
                </div>
              )}
            </>
          )}
        </div>

        {/* CTA */}
        <div style={{ padding: "0 20px" }}>
          <div className="demoCta">
            <div className="demoCtaTitle">Analyse your own portfolio</div>
            <div className="demoCtaSub">
              Get this level of research for every stock you own — conviction scores, forensic checks,
              thesis updates, and earnings previews. All personalised to your portfolio.
            </div>
            <a href="/onboarding" className="demoCtaBtn">Analyse my portfolio →</a>
            <div className="demoCtaSecondary">
              Already have an account? <a href="/login">Sign in</a>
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
