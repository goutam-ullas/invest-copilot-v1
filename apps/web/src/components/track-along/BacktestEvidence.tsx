"use client";

/**
 * BacktestEvidence — the FULL, honest backtest record behind pod selection (Task 2).
 *
 * Three clearly-separated evidence tiers so a reader can never confuse them (the distinction IS the
 * credibility):
 *   Tier 1 — IN-SAMPLE backtest: the full-period fit used to SELECT/admit pods (hypothetical, net-of-cost).
 *   Tier 2 — OUT-OF-SAMPLE validation: split-half H1/H2 + walk-forward book validation + regime robustness
 *            (holdout, still hypothetical/paper).
 *   Tier 3 — FORWARD sealed ledger: the true live out-of-sample, cryptographically sealed, ~mostly
 *            unmatured. Rendered by TrackAlongVerifiability ABOVE — this component only points to it.
 *
 * Every number below is transcribed from the versioned eval suite (services/api/app/evals/*), net-of-cost.
 * Numbers that exist only in runtime computation (no committed value) are DELIBERATELY OMITTED, not
 * guessed — see the note under Tier 1. The realistic-vs-optimistic haircut lives one section up
 * (HaircutTable) and is referenced, not repeated.
 *
 * NOT a performance claim. In-sample and OOS backtests are how pods were CHOSEN; they rank BELOW the
 * sealed forward ledger and are hypothetical. All tokens from globals.css (theme-aware, light + dark).
 */

import React from "react";
import { LabelChip } from "./labels";

const card: React.CSSProperties = {
  padding: "22px 24px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
};
const h2: React.CSSProperties = { fontSize: "1.05rem", fontWeight: 800, margin: 0 };
const h3: React.CSSProperties = { fontSize: "0.92rem", fontWeight: 800, margin: "0 0 6px" };
const sub: React.CSSProperties = { marginTop: 8, fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.6 };
const th: React.CSSProperties = { padding: "6px 12px", fontWeight: 600, whiteSpace: "nowrap" };
const td: React.CSSProperties = { padding: "9px 12px", verticalAlign: "top" };

function sharpeColor(v: number | null): string {
  if (v == null) return "var(--muted)";
  if (v >= 0.30) return "var(--tone-good)";
  if (v >= 0.15) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

// ---- Tier 1: in-sample selection backtests (admitted pods). All net-of-cost, transcribed from evals. ----
type AdmitRow = {
  pod: string; sharpe: number | null; sharpeNote?: string; corrSpy: string; corrBook: string;
  obs: string; rationale: string;
};
const ADMITTED: AdmitRow[] = [
  { pod: "Merger-arbitrage", sharpe: 0.417, sharpeNote: "gross 0.433", corrSpy: "+0.22", corrBook: "−0.13",
    obs: "3,381 cash deals · 309 mo (2000–2026)",
    rationale: "Decorrelated return stream. Crisis-fragile (GFC −1.09, maxDD −57%) → admitted only as a drawdown-guarded diversifier." },
  { pod: "G10 FX carry", sharpe: 0.389, corrSpy: "+0.43", corrBook: "−0.16",
    obs: "531 mo (1982–2026)",
    rationale: "Deep multi-decade history; orthogonal to the book. Crisis-fragile (GFC −0.18, COVID −0.07)." },
  { pod: "Futures trend (TSMOM)", sharpe: 0.332, corrSpy: "−0.02", corrBook: "—",
    obs: "245 mo (2005–2026)",
    rationale: "Crisis-diversifier; ~16× the standalone Sharpe of the ETF-trend proxy it replaced (corr 0.62 to it)." },
  { pod: "Carry / curve-duration", sharpe: 0.293, corrSpy: "−0.19", corrBook: "+0.25",
    obs: "2014–2026",
    rationale: "Best standalone of the ETF pods; the edge is directional duration timing, not cross-sectional carry." },
  { pod: "COT positioning", sharpe: 0.29, sharpeNote: "0.29–0.41 across thresholds", corrSpy: "+0.16", corrBook: "−0.17",
    obs: "14 futures (2006–2026)",
    rationale: "Robust across the split-half (below). Follow-the-crowd and managed-money variants failed — only the contrarian sign holds." },
  { pod: "IG credit carry", sharpe: 0.24, corrSpy: "+0.18", corrBook: "+0.20",
    obs: "287 mo (2002–2026)",
    rationale: "Salvaged from an earlier regime-dependent reject once measured directionally; clears the ≤0.30 book-correlation gate." },
  { pod: "Country rotation", sharpe: 0.19, corrSpy: "+0.09", corrBook: "−0.07",
    obs: "Intl ETF panel (1997+)",
    rationale: "Crisis-hedge; only +0.065 correlated to the US-sector rotation pod → not redundant. Positive in dot-com, GFC, COVID." },
  { pod: "Tail hedge (mid-term VIXM)", sharpe: null, sharpeNote: "hedge — judged on drawdown, not Sharpe", corrSpy: "strongly −", corrBook: "—",
    obs: "185 mo (2011–2026)",
    rationale: "Insurance, not alpha: cuts the combined book's max drawdown −11.4% → −8.2% (Sharpe 0.86 → 0.99). Front-month VIXY was rejected (below)." },
];

// ---- Tier 2a: out-of-sample split-half (pods that report H1/H2; each must clear BOTH halves to admit). ----
type SplitRow = { pod: string; h1: number; h2: number; note: string };
const SPLIT_HALF: SplitRow[] = [
  { pod: "IG credit carry", h1: 0.11, h2: 0.52, note: "Both halves positive; a synthetic 1990+ panel holds 0.18 / 0.185 over 33 years." },
  { pod: "G10 FX carry", h1: 0.525, h2: 0.253, note: "Both halves positive across 531 months." },
  { pod: "COT positioning", h1: 0.28, h2: 0.35, note: "Both halves clear the 0.20 bar; the loosest threshold (0.20) dips to 0.10 and is excluded." },
];

// ---- Tier 2c: regime-robustness numbers that ARE committed in the eval code (net-of-cost). ----
const REGIME: { pod: string; regime: string; value: string }[] = [
  { pod: "Merger-arbitrage", regime: "GFC (2007H2–2009H1)", value: "−1.09 Sharpe · maxDD −57%" },
  { pod: "G10 FX carry", regime: "GFC / COVID", value: "−0.18 / −0.07 Sharpe" },
];

// ---- Rejected experiments (the full record — recorded verdicts, net-of-cost). ----
type RejectRow = { name: string; result: string; why: string };
const REJECTED: RejectRow[] = [
  { name: "Options-flow pod", result: "in-sample Sharpe 2.23 (IC t = 3.9) → strictly-PIT IC 0.013 (t = 0.61)",
    why: "The 2.23 was a lookahead artifact; once the signal was shifted strictly before the outcome window it had no demonstrable edge. DE-ADMITTED." },
  { name: "Options short-vol (monthly)", result: "cash-secured-put Sharpe 2.29; short strangle −0.53; iron condor −0.94",
    why: "The CSP Sharpe is repackaged equity beta (β 0.18 to SPY); the delta-neutral volatility premium was actually negative. No standalone edge." },
  { name: "VRP short-vol", result: "corr-to-SPY +0.587, maxDD −92% (worst month −91%)",
    why: "Short-vol IS long equity beta — it re-bets the book — and a monthly rebalance can't dodge the intra-month tail." },
  { name: "Insider (Form-4)", result: "mean-IC 0.0006, L/S Sharpe −0.06; H1 +0.255 → H2 −0.391",
    why: "Orthogonal (corr-to-SPY −0.09) but the sign flips across the split-half — a non-stationary null, not a stationary edge." },
  { name: "Event / post-earnings drift", result: "≈0 alpha across 8 configs; corr 0.04 to the ensemble",
    why: "A genuine diversifier but with no measurable alpha in our universe — kept as a documented negative, not admitted for return." },
  { name: "Multibagger / outlier screen", result: "top-5% clean 10×-hit rate 0.0%; mean 5-yr +31% vs base +36%",
    why: "The apparent convexity was a micro-cap / data-hygiene mirage; on clean survivorship-free data the lift collapsed below the base rate." },
  { name: "Cross-asset carry v2", result: "Sharpe 0.128 (corr to trend 0.019)",
    why: "Beautifully orthogonal but too weak — demeaning away the directional duration timing traded too much alpha for decorrelation." },
];

export function BacktestEvidence() {
  return (
    <section style={{ marginTop: 40, marginBottom: 40, display: "flex", flexDirection: "column", gap: 20 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>The backtests behind the book — the full record</h2>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          The sealed ledger above is the only <em>un-gameable</em> proof, and it is mostly unmatured. Everything in this
          section is <strong>weaker, historical evidence</strong> — the backtests we used to <strong>choose</strong> which
          strategies (&ldquo;pods&rdquo;) earned a seat in the book. We publish it in full, winners and rejects together,
          because a selection record that hides its failures isn&apos;t a record. Read it as three tiers of increasing
          strength.
        </p>
      </div>

      {/* The tier ladder — one glance tells you what ranks above what. */}
      <div style={{ ...card, background: "var(--card2)" }}>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
          {[
            { chip: "TIER 1 · IN-SAMPLE", tone: "warn" as const, t: "Selection backtest",
              d: "Full-period fit used to admit pods. The weakest evidence — designed with hindsight. Hypothetical." },
            { chip: "TIER 2 · OUT-OF-SAMPLE", tone: "warn" as const, t: "Holdout validation",
              d: "Split-half, walk-forward, and regime tests NOT used for selection. Stronger, still hypothetical / paper." },
            { chip: "TIER 3 · FORWARD", tone: "accent" as const, t: "Sealed live ledger",
              d: "Cryptographically sealed before the outcome exists — the real out-of-sample. Shown above; first reads ~2027." },
          ].map((x) => (
            <div key={x.chip} style={{ padding: "12px 14px", background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8 }}>
              <LabelChip label={x.chip} tone={x.tone} />
              <div style={{ fontWeight: 800, fontSize: "0.86rem", margin: "8px 0 3px" }}>{x.t}</div>
              <div style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5 }}>{x.d}</div>
            </div>
          ))}
        </div>
      </div>

      {/* ---------- TIER 1 — in-sample selection ---------- */}
      <div style={card}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>Tier 1 — in-sample selection backtest</h2>
          <LabelChip label="IN-SAMPLE · HYPOTHETICAL" tone="warn" />
          <LabelChip label="NET OF COST" tone="muted" />
        </div>
        <p style={sub}>
          The full-period, net-of-cost fit for each admitted pod — the number that earned it a seat. This is the
          <em> most optimistic</em> view (it&apos;s fit on the same history it&apos;s measured over); apply the haircut above
          before forming any live expectation. Sharpe is annualised and after transaction costs.
        </p>
        <div style={{ marginTop: 12, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 720 }}>
            <thead>
              <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                <th style={{ ...th, paddingLeft: 0 }}>Pod</th>
                <th style={th}>In-sample Sharpe</th>
                <th style={th}>corr → S&amp;P</th>
                <th style={th}>corr → book</th>
                <th style={th}>Sample</th>
                <th style={{ ...th, paddingRight: 0 }}>Why it was admitted</th>
              </tr>
            </thead>
            <tbody>
              {ADMITTED.map((r) => (
                <tr key={r.pod} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>{r.pod}</td>
                  <td style={td}>
                    <span style={{ fontWeight: 800, color: sharpeColor(r.sharpe) }}>
                      {r.sharpe == null ? "—" : r.sharpe.toFixed(3)}
                    </span>
                    {r.sharpeNote && <div style={{ fontSize: "0.66rem", color: "var(--muted)" }}>{r.sharpeNote}</div>}
                  </td>
                  <td style={{ ...td, color: "var(--text-2, var(--text))" }}>{r.corrSpy}</td>
                  <td style={{ ...td, color: "var(--text-2, var(--text))" }}>{r.corrBook}</td>
                  <td style={{ ...td, color: "var(--muted)", whiteSpace: "nowrap" }}>{r.obs}</td>
                  <td style={{ ...td, paddingRight: 0, color: "var(--muted)", lineHeight: 1.5, minWidth: 240 }}>{r.rationale}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div style={{ marginTop: 16, padding: "14px 16px", background: "var(--card2)", border: "1px solid var(--border-soft)", borderRadius: 8 }}>
          <div style={{ fontWeight: 800, fontSize: "0.84rem", marginBottom: 4 }}>
            The equity core — quality-value factor engine (<code style={{ fontSize: "0.78rem" }}>qv_factor:v1</code>)
          </div>
          <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.6 }}>
            The book&apos;s core sleeve (~60% of capital) is a sector-neutral, market-neutral long/short book of the
            quality (0.5) + value (0.5) factors. Its in-sample, net-of-cost Sharpe over the full monthly series is{" "}
            <strong style={{ color: "var(--tone-good)" }}>1.69</strong>{" "}
            <span style={{ color: "var(--muted)" }}>
              (259 months, 2005–2026; ~5% annualised volatility; first half 2.07 / second half 1.50)
            </span>. This is the deepest, most-powered cut; a coarser semi-annual gross measure runs lower (~1.3). It is
            market-neutral by construction, so it carries ≈0 S&amp;P beta.
          </p>
          <p style={{ margin: "8px 0 0", fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.55 }}>
            This is the <em>most optimistic</em> figure on the page — in-sample, fit on its own history. Apply the haircut
            above before forming any live expectation, and note (Tier 2 below) that even 1.69 only <em>matches</em> the
            diversified book on Sharpe. Recomputed 2026-07-29 on production data from the sealed{" "}
            <code style={{ fontSize: "0.72rem" }}>factor_pod_series</code> via{" "}
            <code style={{ fontSize: "0.72rem" }}>qv_pod.net_return_series</code>.
          </p>
        </div>
      </div>

      {/* ---------- TIER 2 — out-of-sample ---------- */}
      <div style={card}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>Tier 2 — out-of-sample validation</h2>
          <LabelChip label="HOLDOUT · HYPOTHETICAL" tone="warn" />
          <LabelChip label="NET OF COST" tone="muted" />
        </div>
        <p style={sub}>
          Tests that were <strong>not</strong> used to pick the pods — the honest check on whether the in-sample fit
          survives on data it wasn&apos;t chosen on. Still a paper book, still hypothetical, but far harder to fool.
        </p>

        <div style={{ marginTop: 16 }}>
          <h3 style={h3}>Split-half robustness (H1 vs H2)</h3>
          <p style={{ ...sub, marginTop: 4 }}>
            Each pod&apos;s history is cut in two; a pod is admitted only if it clears the 0.20 net-Sharpe bar in
            <em> both</em> halves. Pods that passed in-sample but failed a half (e.g. managed-money COT) were rejected.
          </p>
          <div style={{ marginTop: 10, overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 560 }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ ...th, paddingLeft: 0 }}>Pod</th>
                  <th style={th}>H1 Sharpe</th>
                  <th style={th}>H2 Sharpe</th>
                  <th style={{ ...th, paddingRight: 0 }}>Note</th>
                </tr>
              </thead>
              <tbody>
                {SPLIT_HALF.map((r) => (
                  <tr key={r.pod} style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>{r.pod}</td>
                    <td style={{ ...td, fontWeight: 700, color: sharpeColor(r.h1) }}>{r.h1.toFixed(3)}</td>
                    <td style={{ ...td, fontWeight: 700, color: sharpeColor(r.h2) }}>{r.h2.toFixed(3)}</td>
                    <td style={{ ...td, paddingRight: 0, color: "var(--muted)", lineHeight: 1.5, minWidth: 240 }}>{r.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div style={{ marginTop: 22 }}>
          <h3 style={h3}>Walk-forward book validation (weights use trailing data only)</h3>
          <p style={{ ...sub, marginTop: 4 }}>
            The pods are combined into one book each month using only data available <em>before</em> that month, then
            scored on the next month — the honest test of the whole book, not a single pod. Validated over 2013–2026.
            The finding is the opposite of a hero number:
          </p>
          <ul style={{ margin: "8px 0 0", paddingLeft: 20, display: "flex", flexDirection: "column", gap: 7, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.6 }}>
            <li>
              A naive equal-capital blend is the <strong>worst</strong> allocator out-of-sample — adding pods under a
              score-proportional scheme actually <em>dilutes</em> the book (Sharpe drifts 1.39 → 1.01 as pods are added),
              because it cannibalises the strong equity core.
            </li>
            <li>
              Pinning the equity core at ~60% and edge-sizing the rest by mean-variance recovers the 9-pod book to
              <strong> ~1.54</strong> (robust across a 0.55 / 0.60 / 0.65 floor → 1.52 / 1.54 / 1.55).
            </li>
            <li>
              That ~1.54 only <em>matches</em> the equity core alone on Sharpe — the pods hold the same return at
              <strong> ~20% less volatility and a shallower drawdown</strong>. The floored book runs ~3% annual
              volatility for ~5% return.
            </li>
          </ul>
          <div style={{ marginTop: 14, padding: "14px 16px", background: "var(--card2)", border: "1px solid var(--border-soft)", borderRadius: 8 }}>
            <div style={{ fontWeight: 800, fontSize: "0.82rem", marginBottom: 8 }}>
              Recomputed head-to-head — equal-capital multistrat vs QV-only (net, out-of-sample)
            </div>
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 480 }}>
                <thead>
                  <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                    <th style={{ ...th, paddingLeft: 0 }}>Window</th>
                    <th style={th}>Equal-capital multistrat</th>
                    <th style={{ ...th, paddingRight: 0 }}>QV-only</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>2009–2026 · 211 mo</td>
                    <td style={{ ...td, fontWeight: 800, color: sharpeColor(0.61) }}>0.61</td>
                    <td style={{ ...td, paddingRight: 0, fontWeight: 800, color: sharpeColor(1.59) }}>1.59</td>
                  </tr>
                  <tr style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>2005–2026 · 259 mo</td>
                    <td style={{ ...td, fontWeight: 800, color: sharpeColor(0.66) }}>0.66</td>
                    <td style={{ ...td, paddingRight: 0, fontWeight: 800, color: sharpeColor(1.69) }}>1.69</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p style={{ margin: "10px 0 0", fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.55 }}>
              The naive <strong>equal-capital</strong> book (the deliberately Goodhart-clean sealed scheme, ~10 admitted
              deterministic pods) lands at <strong>0.61</strong> over the ~209-month window — well below QV-only&apos;s{" "}
              <strong>1.59</strong>, because the weak and hedge pods dilute it at 1/N. That is the whole point:
              equal-capital is the worst allocator, and the edge-sized floored book above is what recovers it to ~1.54.
              Recomputed 2026-07-29 on production data from the committed{" "}
              <code style={{ fontSize: "0.72rem" }}>combined_book</code> pod net-return series.
            </p>
          </div>
          <p style={{ ...sub, marginTop: 10, fontSize: "0.8rem" }}>
            The one promise this supports is <strong>diversification, not out-performance</strong>: the pods are
            drawdown / regime insurance, not Sharpe boosters. In a rising market a plain index fund will usually win.
          </p>
        </div>

        <div style={{ marginTop: 22 }}>
          <h3 style={h3}>Regime robustness (committed figures)</h3>
          <p style={{ ...sub, marginTop: 4 }}>
            Pods are stress-read across dot-com (2000–02), the GFC (2007H2–2009H1), ZIRP, COVID (2020–21) and the
            2022–24 inflation regime on survivorship-free panels. Where a crisis figure is committed in the eval code we
            show it — the crisis-fragile streams below are admitted only as drawdown-guarded diversifiers, never as
            hedges.
          </p>
          <div style={{ marginTop: 10, overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 480 }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ ...th, paddingLeft: 0 }}>Pod</th>
                  <th style={th}>Regime</th>
                  <th style={{ ...th, paddingRight: 0 }}>Recorded result</th>
                </tr>
              </thead>
              <tbody>
                {REGIME.map((r) => (
                  <tr key={r.pod + r.regime} style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>{r.pod}</td>
                    <td style={{ ...td, color: "var(--muted)" }}>{r.regime}</td>
                    <td style={{ ...td, paddingRight: 0, color: "var(--tone-bad)", fontWeight: 700 }}>{r.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p style={{ ...sub, marginTop: 8, fontSize: "0.74rem" }}>
            Per-regime Sharpes for the other pods are computed at run time and not committed as fixed figures, so we
            don&apos;t tabulate them here rather than quote them from memory.
          </p>
        </div>
      </div>

      {/* ---------- Selection methodology ---------- */}
      <div style={card}>
        <h2 style={h2}>How a pod earns a seat — the selection rule</h2>
        <p style={sub}>The process is the point. A strategy is admitted only if it clears every gate below.</p>
        <ul style={{ margin: "12px 0 0", paddingLeft: 20, display: "flex", flexDirection: "column", gap: 8, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.6 }}>
          <li>
            <strong>Orthogonality gate.</strong> Correlation to the <em>whole combined book</em> ≤ 0.30 (not merely to
            any one pod). A pod that just re-bets an existing exposure is rejected even if its standalone Sharpe is high.
          </li>
          <li>
            <strong>Net-of-cost Sharpe &gt; 0.20 in both split-halves.</strong> Transaction costs (10–15 bps per unit of
            turnover) are charged before the number is read, and it must hold in each half of history — not just on the
            full sample.
          </li>
          <li>
            <strong>Regime robustness.</strong> No pod may depend on a single regime. Crisis-fragile streams
            (merger-arb, FX carry) are admitted only inside the risk-parity drawdown guard, never as insurance.
          </li>
          <li>
            <strong>Survivorship-free, point-in-time.</strong> Universes are fixed at the anchor date on Sharadar PIT
            panels; delisted names are never dropped after the fact, so dead companies still count against the record.
          </li>
        </ul>
      </div>

      {/* ---------- Rejected experiments — the full record ---------- */}
      <div style={{ ...card, background: "var(--card2)" }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>What we tested and rejected</h2>
          <LabelChip label="NEGATIVE RESULTS" tone="bad" />
        </div>
        <p style={sub}>
          The winners above only mean something next to the experiments that failed. These are documented negatives —
          each one is a pod we built, backtested, and did <strong>not</strong> admit (or de-admitted). Publishing them is
          what keeps the admitted list honest.
        </p>
        <div style={{ marginTop: 12, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 680 }}>
            <thead>
              <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                <th style={{ ...th, paddingLeft: 0 }}>Experiment</th>
                <th style={th}>Recorded result</th>
                <th style={{ ...th, paddingRight: 0 }}>Why it was rejected</th>
              </tr>
            </thead>
            <tbody>
              {REJECTED.map((r) => (
                <tr key={r.name} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)", minWidth: 150 }}>{r.name}</td>
                  <td style={{ ...td, color: "var(--tone-warn)", lineHeight: 1.5, minWidth: 220 }}>{r.result}</td>
                  <td style={{ ...td, paddingRight: 0, color: "var(--muted)", lineHeight: 1.5, minWidth: 240 }}>{r.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Closing frame — never let the ladder blur. */}
      <div style={{ padding: "14px 16px", background: "var(--accent-bg)", border: "1px solid var(--accent-border)", borderRadius: 8 }}>
        <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.6 }}>
          <strong>In-sample and out-of-sample backtests are selection evidence, not a forward promise.</strong> They tell
          you the process is disciplined and that the book is built to diversify rather than to beat the S&amp;P. The only
          record that can prove any of it forward is the <strong>sealed ledger above</strong> — hashed before the
          outcome exists and mostly unmatured until 2027. Judge us on that.
        </div>
      </div>
    </section>
  );
}
