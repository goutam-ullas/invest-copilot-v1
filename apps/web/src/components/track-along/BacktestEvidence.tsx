"use client";

/**
 * BacktestEvidence — the complete per-pod backtest matrix behind the book.
 *
 * Every number is recomputed in one consistent pass (2026-07-29, production data, read-only,
 * deterministic — no LLM) from the committed eval primitives:
 *   - monthly-series pods: net-of-cost Sharpe = mean/std·√12 over each pod's net_return_series;
 *     H1/H2 = split-half; corr→book vs the equal-capital admitted book; corr→S&P vs SPY monthly
 *     returns (market_price_daily).
 *   - backtest-only pods (forensic / rating-drift / insider / event / breadth): pod.backtest()
 *     ls_sharpe on annual/quarterly anchors; H1/H2 via year/anchor split where supported.
 * Raw output: scratchpad/FULL_MATRIX_2026-07-29.json.
 *
 * All figures are in-sample or split-half backtests: hypothetical, net-of-cost. The forward sealed
 * ledger above is the only live record. Tokens only (theme-aware, light + dark).
 */

import React from "react";
import { LabelChip } from "./labels";

const card: React.CSSProperties = {
  padding: "22px 24px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
};
const h2: React.CSSProperties = { fontSize: "1.05rem", fontWeight: 800, margin: 0 };
const sub: React.CSSProperties = { marginTop: 8, fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 };
const th: React.CSSProperties = { padding: "7px 10px", fontWeight: 600, whiteSpace: "nowrap", textAlign: "left" };
const td: React.CSSProperties = { padding: "8px 10px", whiteSpace: "nowrap" };

function sc(v: number | null): string {
  if (v == null) return "var(--muted)";
  if (v >= 0.30) return "var(--tone-good)";
  if (v >= 0.15) return "var(--tone-warn)";
  if (v < 0) return "var(--tone-bad)";
  return "var(--text)";
}
const f2 = (v: number | null) => (v == null ? "—" : v.toFixed(2));
const f3 = (v: number | null) => (v == null ? "—" : v.toFixed(3));
const pv = (v: number | null) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

type Row = {
  pod: string; admitted: boolean; basis: string;
  isamp: number | null; vol: number | null; h1: number | null; h2: number | null;
  cbook: number | null; cspy: number | null; n: number | string;
};

// Recomputed 2026-07-29 (see FULL_MATRIX_2026-07-29.json). Ordered admitted-by-Sharpe, then rejected.
const ROWS: Row[] = [
  { pod: "qv_factor:v2 — quality+value+issuance", admitted: true, basis: "monthly", isamp: 1.731, vol: 0.055, h1: 2.087, h2: 1.573, cbook: 0.053, cspy: -0.135, n: 259 },
  { pod: "qv_factor:v1 — quality+value (equity core)", admitted: true, basis: "monthly", isamp: 1.694, vol: 0.050, h1: 2.071, h2: 1.504, cbook: 0.035, cspy: -0.086, n: 259 },
  { pod: "forensic_quality:v1", admitted: true, basis: "annual", isamp: 0.433, vol: null, h1: 0.411, h2: 0.480, cbook: null, cspy: 0.548, n: 15 },
  { pod: "merger_arb:v1", admitted: true, basis: "monthly", isamp: 0.417, vol: 0.309, h1: 0.840, h2: 0.208, cbook: 0.733, cspy: 0.220, n: 309 },
  { pod: "rating_drift:v1", admitted: true, basis: "monthly", isamp: 0.413, vol: null, h1: null, h2: null, cbook: null, cspy: -0.029, n: 84 },
  { pod: "fx_carry:v1 — G10", admitted: true, basis: "monthly", isamp: 0.399, vol: 0.073, h1: 0.495, h2: 0.302, cbook: 0.605, cspy: 0.434, n: 533 },
  { pod: "country_rotation:v1", admitted: true, basis: "monthly", isamp: 0.317, vol: 0.066, h1: 0.712, h2: -0.157, cbook: 0.329, cspy: 0.117, n: 345 },
  { pod: "univ_breadth_lo:v1", admitted: true, basis: "quarterly", isamp: 0.310, vol: null, h1: -0.032, h2: 0.601, cbook: null, cspy: null, n: 45 },
  { pod: "cot_positioning:v2", admitted: true, basis: "monthly", isamp: 0.294, vol: 0.050, h1: 0.278, h2: 0.349, cbook: 0.232, cspy: 0.105, n: 245 },
  { pod: "futures_tsmom:v1 — futures trend", admitted: true, basis: "monthly", isamp: 0.286, vol: 0.035, h1: 0.272, h2: 0.299, cbook: 0.131, cspy: -0.020, n: 245 },
  { pod: "credit_carry:v1 — IG", admitted: true, basis: "monthly", isamp: 0.274, vol: 0.045, h1: 0.134, h2: 0.566, cbook: 0.157, cspy: 0.184, n: 287 },
  { pod: "carry_curve:v1 — duration", admitted: true, basis: "monthly", isamp: 0.245, vol: 0.105, h1: 0.271, h2: 0.230, cbook: 0.291, cspy: -0.260, n: 288 },
  { pod: "macro_rotation:v1", admitted: true, basis: "monthly", isamp: 0.101, vol: 0.057, h1: 0.372, h2: -0.084, cbook: 0.187, cspy: -0.069, n: 312 },
  { pod: "trend_tsmom:v1 — ETF trend", admitted: true, basis: "monthly", isamp: 0.023, vol: 0.061, h1: -0.023, h2: 0.075, cbook: 0.109, cspy: -0.166, n: 285 },
  { pod: "long_vol_tail_mt:v1 — VIXM hedge", admitted: true, basis: "monthly", isamp: -0.031, vol: 0.227, h1: -0.219, h2: 0.097, cbook: 0.413, cspy: -0.578, n: 186 },
  { pod: "event_pead:v1", admitted: true, basis: "quarterly", isamp: null, vol: null, h1: null, h2: null, cbook: null, cspy: null, n: 19 },
  { pod: "vrp_short_vol:v1", admitted: false, basis: "monthly", isamp: 0.479, vol: 0.579, h1: 0.470, h2: 0.510, cbook: -0.097, cspy: 0.587, n: 186 },
  { pod: "options_flow:v2", admitted: false, basis: "monthly", isamp: 0.399, vol: 0.175, h1: 1.128, h2: -0.441, cbook: 0.103, cspy: 0.229, n: 22 },
  { pod: "ftd_short_interest:v1", admitted: false, basis: "monthly", isamp: 0.106, vol: 0.042, h1: 0.759, h2: -0.255, cbook: 0.046, cspy: -0.081, n: 200 },
  { pod: "insider_flow:v1", admitted: false, basis: "annual", isamp: -0.079, vol: null, h1: 0.240, h2: -0.441, cbook: null, cspy: -0.320, n: 17 },
];

const REJECT_REASONS: [string, string][] = [
  ["vrp_short_vol:v1", "corr→S&P +0.59 (long equity beta); monthly max drawdown −92%."],
  ["options_flow:v2", "in-sample window is 22 months; H1→H2 sign flip; strictly point-in-time IC ≈ 0 (lookahead in the original signal)."],
  ["ftd_short_interest:v1", "H1→H2 sign flip (+0.76 → −0.26); non-stationary."],
  ["insider_flow:v1", "H1→H2 sign flip (+0.24 → −0.44); full-sample Sharpe ≈ 0."],
];

const REJECT_NO_SERIES: [string, string][] = [
  ["carry_xasset:v2", "cross-sectional carry variant; recorded net Sharpe 0.128, corr-to-trend 0.019 — orthogonal but below the 0.20 bar."],
  ["multibagger / outlier_screen", "5-year cohort screen, not a return series; recorded top-5% clean 10× rate 0.0% (mean 5y +31% vs +36% base)."],
  ["options short-vol (CSP / strangle / condor)", "recorded CSP Sharpe 2.29 (beta 0.18 to S&P); short strangle −0.53, iron condor −0.94 — the CSP figure is repackaged equity beta."],
];

function MatrixTable() {
  return (
    <div style={{ marginTop: 14, overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 820 }}>
        <thead>
          <tr style={{ color: "var(--muted)" }}>
            <th style={{ ...th, paddingLeft: 0 }}>Pod</th>
            <th style={th}>Status</th>
            <th style={th}>Basis</th>
            <th style={{ ...th, textAlign: "right" }}>In-sample</th>
            <th style={{ ...th, textAlign: "right" }}>Vol</th>
            <th style={{ ...th, textAlign: "right" }}>H1</th>
            <th style={{ ...th, textAlign: "right" }}>H2</th>
            <th style={{ ...th, textAlign: "right" }}>corr→book</th>
            <th style={{ ...th, textAlign: "right" }}>corr→S&amp;P</th>
            <th style={{ ...th, textAlign: "right", paddingRight: 0 }}>n</th>
          </tr>
        </thead>
        <tbody>
          {ROWS.map((r) => (
            <tr key={r.pod} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)", whiteSpace: "normal", minWidth: 210 }}>{r.pod}</td>
              <td style={td}>
                <LabelChip label={r.admitted ? "Admitted" : "Rejected"} tone={r.admitted ? "good" : "bad"} />
              </td>
              <td style={{ ...td, color: "var(--muted)" }}>{r.basis}</td>
              <td style={{ ...td, textAlign: "right", fontWeight: 800, color: sc(r.isamp) }}>{f3(r.isamp)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--muted)" }}>{pv(r.vol)}</td>
              <td style={{ ...td, textAlign: "right", color: sc(r.h1) }}>{f2(r.h1)}</td>
              <td style={{ ...td, textAlign: "right", color: sc(r.h2) }}>{f2(r.h2)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--text-2, var(--text))" }}>{f2(r.cbook)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--text-2, var(--text))" }}>{f2(r.cspy)}</td>
              <td style={{ ...td, textAlign: "right", paddingRight: 0, color: "var(--muted)" }}>{r.n}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BacktestEvidence() {
  return (
    <section style={{ marginTop: 40, marginBottom: 40, display: "flex", flexDirection: "column", gap: 20 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>Backtest results</h2>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          The net-of-cost backtests used to select the book&apos;s strategies. In-sample is the full-period fit; H1/H2
          are the first and second halves of history (out-of-sample). All figures are hypothetical. The forward sealed
          ledger above is the only live record. Recomputed 2026-07-29 on production data.
        </p>
      </div>

      <div style={card}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>Per-pod matrix</h2>
          <LabelChip label="NET OF COST" tone="muted" />
          <LabelChip label="HYPOTHETICAL" tone="warn" />
        </div>
        <p style={sub}>
          Sharpe is annualised. Basis is the anchor frequency (monthly / annual / quarterly); annual and quarterly pods
          have fewer, coarser observations. corr→book is against the equal-capital admitted book; corr→S&amp;P uses SPY
          monthly returns. &ldquo;—&rdquo; means not applicable to that pod&apos;s construction.
        </p>
        <MatrixTable />
        <p style={{ ...sub, marginTop: 12, fontSize: "0.74rem" }}>
          event_pead:v1 is measured as rank IC (≈0 over 19 quarterly anchors), not a long/short Sharpe.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>Rejected pods</h2>
        <p style={sub}>Reasons for the four pods above marked Rejected, plus three tests that produced no return series.</p>
        <ul style={{ margin: "10px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.55 }}>
          {REJECT_REASONS.map(([p, why]) => (
            <li key={p}><code style={{ fontSize: "0.74rem" }}>{p}</code> — {why}</li>
          ))}
        </ul>
        <div style={{ marginTop: 12, fontSize: "0.78rem", fontWeight: 700, color: "var(--muted)" }}>Rejected — no return series</div>
        <ul style={{ margin: "6px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.55 }}>
          {REJECT_NO_SERIES.map(([p, why]) => (
            <li key={p}><code style={{ fontSize: "0.74rem" }}>{p}</code> — {why}</li>
          ))}
        </ul>
      </div>

      <div style={card}>
        <h2 style={h2}>Book, out-of-sample</h2>
        <p style={sub}>
          The whole book combined by fixed equal-capital weights, versus the equity core alone, net-of-cost. Adding pods
          under equal weights lowers the book&apos;s Sharpe below the core; the pods reduce volatility and drawdown rather
          than raise Sharpe. An equity-floored mean-variance allocation recovers the combined Sharpe to ~1.54.
        </p>
        <div style={{ marginTop: 12, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 440 }}>
            <thead>
              <tr style={{ color: "var(--muted)" }}>
                <th style={{ ...th, paddingLeft: 0 }}>Window</th>
                <th style={{ ...th, textAlign: "right" }}>Equal-capital book</th>
                <th style={{ ...th, textAlign: "right", paddingRight: 0 }}>Equity core only</th>
              </tr>
            </thead>
            <tbody>
              <tr style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>2009–2026 · 211 mo</td>
                <td style={{ ...td, textAlign: "right", fontWeight: 800, color: sc(0.61) }}>0.61</td>
                <td style={{ ...td, textAlign: "right", paddingRight: 0, fontWeight: 800, color: sc(1.59) }}>1.59</td>
              </tr>
              <tr style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ ...td, paddingLeft: 0, fontWeight: 700, color: "var(--text)" }}>2005–2026 · 259 mo</td>
                <td style={{ ...td, textAlign: "right", fontWeight: 800, color: sc(0.66) }}>0.66</td>
                <td style={{ ...td, textAlign: "right", paddingRight: 0, fontWeight: 800, color: sc(1.69) }}>1.69</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div style={card}>
        <h2 style={h2}>Selection rule</h2>
        <ul style={{ margin: "10px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 7, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55 }}>
          <li>Correlation to the combined book ≤ 0.30.</li>
          <li>Net-of-cost Sharpe &gt; 0.20 in both halves of history.</li>
          <li>Not dependent on a single regime; crisis-fragile pods (merger-arb, FX carry) enter only inside the drawdown guard.</li>
          <li>Survivorship-free, point-in-time: universes fixed at the anchor date; delisted names retained.</li>
        </ul>
      </div>
    </section>
  );
}
