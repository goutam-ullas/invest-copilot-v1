"use client";

/**
 * BacktestEvidence — the per-pod backtest matrix behind the book.
 *
 * RESTATED 2026-07-31. The prior version of this table (recomputed 2026-07-29 from
 * FULL_MATRIX_2026-07-29.json) was wrong in two directions at once, and both are corrected here:
 *
 *   1. SHARPES WERE OVERSTATED. The research pipeline was winsorizing REALIZED forward returns at
 *      p2/p98 before forming the long/short spread (a look-ahead — those percentiles are unknowable
 *      at trade time), dropping names that delisted mid-hold, and applying no short-side borrow cost
 *      or shortability constraint at all. The equity core showed 1.694; restated it is 0.159 as a
 *      long/short book — an exact null (FF5+MOM alpha 0.08%, t 0.09).
 *      (Corrected 2026-08-20: this line said 0.283, which is the fifth of SIX rungs. The final
 *      rung — per-instrument costs on Σ|Δw| plus value denominators rebuilt at the anchor price —
 *      was missing from the table, so the page understated its own correction on the one number
 *      most likely to be quoted.)
 *   2. CORRELATIONS WERE ALSO OVERSTATED. corr→book was computed against a book CONTAINING the pod
 *      being tested. merger_arb runs 30.9% vol, so in an equal-capital book it dominated the book's
 *      own variance and scored 0.733 against itself; leave-one-out it is −0.165. Five "admitted"
 *      pods were displayed above the page's own stated 0.30 gate as a result.
 *
 * Full derivation, per-defect direction and magnitude:
 * docs/forecasting/restatement-v2-2026-07-31.md
 *
 * All figures are in-sample or split-half backtests: hypothetical, net-of-cost. The forward sealed
 * ledger above is the only live record. Tokens only (theme-aware, light + dark).
 */

import React from "react";
import { HaircutTable, LabelChip, strategyName } from "./labels";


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

// ---------------------------------------------------------------------------
// The equity core, step by step. The ladder IS the result — a single restated number
// invites "why did it change"; each row answers it.
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// ALPHA pods — judged on edge. corr→book is LEAVE-ONE-OUT. "Survives search" is the
// deflated-Sharpe probability at 22 candidate pods (Bailey & López de Prado).
// Recomputed 2026-08-01 at PER-INSTRUMENT costs (previously a flat 10bps for every pod, from FX to
// mid-cap equity). The ranking changed — fx_carry and merger_arb swapped — but no pod's verdict did.
// ---------------------------------------------------------------------------
type AlphaRow = {
  pod: string; sharpe: number; vol: number | null; cbook: number; dsr: number;
  gfc: number | null; cspy: number | null; n: number; flag?: string;
};
const ALPHA_PODS: AlphaRow[] = [
  { pod: "merger_arb:v1", sharpe: 0.404, vol: 0.309, cbook: -0.164, dsr: 0.832, gfc: -0.432, cspy: 0.220, n: 309,
    flag: "GFC −43%, COVID −22%" },
  { pod: "fx_carry:v1 — G10", sharpe: 0.419, vol: 0.073, cbook: -0.216, dsr: 0.834, gfc: -0.171, cspy: 0.434, n: 533,
    flag: "fair-weather: moves with the rest of the portfolio exactly when the portfolio is falling" },
  { pod: "cot_positioning:v2", sharpe: 0.366, vol: 0.050, cbook: -0.062, dsr: 0.661, gfc: -0.078, cspy: 0.105, n: 245 },
  { pod: "futures_tsmom:v1 — futures trend", sharpe: 0.323, vol: 0.035, cbook: 0.015, dsr: 0.595, gfc: 0.061, cspy: -0.020, n: 245 },
  { pod: "qv_factor:v1 — quality+value, long/short", sharpe: 0.283, vol: 0.062, cbook: 0.074, dsr: 0.545, gfc: 0.143, cspy: -0.086, n: 259,
    flag: "retired in its long/short form — see the equity strategy above" },
  { pod: "credit_carry:v1 — IG", sharpe: 0.295, vol: 0.045, cbook: 0.06, dsr: 0.549, gfc: -0.181, cspy: 0.184, n: 287 },
  { pod: "carry_curve:v1 — duration", sharpe: 0.25, vol: 0.104, cbook: -0.015, dsr: 0.462, gfc: 0.149, cspy: -0.260, n: 288 },
];

// ---------------------------------------------------------------------------
// HEDGE pods — judged on crisis P&L, NOT on Sharpe. Insurance is expected to bleed in
// calm markets; ranking it by Sharpe is a category error.
// ---------------------------------------------------------------------------
type HedgeRow = { pod: string; sharpe: number; cbook: number; tailCorr: number; pays: string; meanCrisis: number; best: string };
const HEDGE_PODS: HedgeRow[] = [
  { pod: "long_vol_tail_mt:v1 — VIXM", sharpe: -0.039, cbook: -0.176, tailCorr: -0.271, pays: "3 of 5", meanCrisis: 0.221,
    best: "COVID +84.0%, Volmageddon +23.9%, EU 2011 +24.2%" },
  { pod: "macro_rotation:v1", sharpe: 0.124, cbook: 0.000, tailCorr: -0.109, pays: "5 of 7", meanCrisis: 0.044,
    best: "dot-com +12.7%, inflation 2022 +15.2%" },
  { pod: "country_rotation:v1", sharpe: 0.309, cbook: -0.079, tailCorr: -0.015, pays: "5 of 8", meanCrisis: 0.017,
    best: "dot-com +5.4%, GFC +5.5%" },
];

// Pods whose figures predate the restatement and have NOT been re-measured. Shown with their old
// numbers and flagged, rather than silently mixed in with restated ones.
const NOT_REMEASURED: [string, string][] = [
  ["forensic_quality:v1", "0.433 on 15 annual anchors"],
  ["rating_drift:v1", "0.413 on 84 monthly anchors"],
  ["univ_breadth_lo:v1", "0.310 on 45 quarterly anchors"],
  ["trend_tsmom:v1 — ETF trend", "0.023; superseded by the futures trend strategy"],
];

const REJECT_REASONS: [string, string][] = [
  ["vrp_short_vol:v1", "corr→S&P +0.59 (long equity beta); monthly max drawdown −92%."],
  ["options_flow:v2", "edge was a look-ahead artifact — month-aggregated put/call overlapped the forward-return window; point-in-time IC ≈ 0."],
  ["ftd_short_interest:v1", "H1→H2 sign flip (+0.76 → −0.26); non-stationary."],
  ["insider_flow:v1", "H1→H2 sign flip (+0.24 → −0.44); full-sample Sharpe ≈ 0."],
];
const REJECT_NO_SERIES: [string, string][] = [
  ["event_pead:v1", "rank IC ≈ 0 over 19 quarterly anchors; no long/short series."],
  ["carry_xasset:v2", "cross-sectional carry variant; net Sharpe 0.128, orthogonal but below the bar."],
  ["options short-vol (CSP / strangle / condor)", "CSP Sharpe 2.29 is repackaged equity beta (beta 0.18 to S&P); short strangle −0.53, iron condor −0.94."],
];

function AlphaTable() {
  return (
    <div style={{ marginTop: 14, overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 840 }}>
        <thead>
          <tr style={{ color: "var(--muted)" }}>
            <th style={{ ...th, paddingLeft: 0 }}>Strategy</th>
            <th style={{ ...th, textAlign: "right" }} title="Return per unit of risk. Higher is better; above 1 is strong.">Return vs risk</th>
            <th style={{ ...th, textAlign: "right" }} title="Annualised volatility — how much the value swings.">Swing</th>
            <th style={{ ...th, textAlign: "right" }} title="Correlation to the rest of the portfolio, excluding itself. Near zero means it adds something the others do not.">Overlap with the rest</th>
            <th style={{ ...th, textAlign: "right" }} title="Probability the result beats what the best of 22 attempts would show with no skill at all. Above 0.95 is the bar.">Beats luck</th>
            <th style={{ ...th, textAlign: "right" }} title="Return through the 2008 global financial crisis.">In 2008</th>
            <th style={{ ...th, textAlign: "right" }} title="Correlation to the S&P 500.">Overlap with the market</th>
            <th style={{ ...th, textAlign: "right", paddingRight: 0 }} title="Number of monthly observations behind the figures.">Months</th>
          </tr>
        </thead>
        <tbody>
          {ALPHA_PODS.map((r) => (
            <tr key={r.pod} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ ...td, paddingLeft: 0, whiteSpace: "normal", minWidth: 220 }}>
                <div style={{ fontWeight: 700, color: "var(--text)" }}>{strategyName(r.pod)}</div>
                {r.flag ? <div style={{ fontSize: "0.7rem", color: "var(--tone-warn)", marginTop: 2 }}>{r.flag}</div> : null}
              </td>
              <td style={{ ...td, textAlign: "right", fontWeight: 800, color: sc(r.sharpe) }}>{f3(r.sharpe)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--muted)" }}>{pv(r.vol)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--text-2, var(--text))" }}>{f2(r.cbook)}</td>
              <td style={{ ...td, textAlign: "right", fontWeight: 700, color: r.dsr > 0.95 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                {r.dsr.toFixed(2)}
              </td>
              <td style={{ ...td, textAlign: "right", color: (r.gfc ?? 0) < 0 ? "var(--tone-bad)" : "var(--text)" }}>{pv(r.gfc)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--text-2, var(--text))" }}>{f2(r.cspy)}</td>
              <td style={{ ...td, textAlign: "right", paddingRight: 0, color: "var(--muted)" }}>{r.n}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HedgeTable() {
  return (
    <div style={{ marginTop: 14, overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 760 }}>
        <thead>
          <tr style={{ color: "var(--muted)" }}>
            <th style={{ ...th, paddingLeft: 0 }}>Strategy</th>
            <th style={{ ...th, textAlign: "right" }} title="How many of the crises it lived through it made money in.">Crises it helped in</th>
            <th style={{ ...th, textAlign: "right" }} title="Average return across those crises.">Average crisis return</th>
            <th style={{ ...th, textAlign: "right" }} title="Correlation to the rest of the portfolio during its worst months — the moment a hedge has to be uncorrelated.">Overlap when it hurts</th>
            <th style={{ ...th, textAlign: "right", paddingRight: 0 }} title="Shown for completeness. A hedge is not judged on this — the best of these has a negative one.">Return vs risk (not the test)</th>
          </tr>
        </thead>
        <tbody>
          {HEDGE_PODS.map((r) => (
            <tr key={r.pod} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ ...td, paddingLeft: 0, whiteSpace: "normal", minWidth: 220 }}>
                <div style={{ fontWeight: 700, color: "var(--text)" }}>{strategyName(r.pod)}</div>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>{r.best}</div>
              </td>
              <td style={{ ...td, textAlign: "right", fontWeight: 700, color: "var(--tone-good)" }}>{r.pays}</td>
              <td style={{ ...td, textAlign: "right", fontWeight: 800, color: "var(--tone-good)" }}>{pv(r.meanCrisis)}</td>
              <td style={{ ...td, textAlign: "right", color: "var(--text-2, var(--text))" }}>{f2(r.tailCorr)}</td>
              <td style={{ ...td, textAlign: "right", paddingRight: 0, color: "var(--muted)" }}>{f3(r.sharpe)}</td>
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
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>How a strategy earns its place</h2>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          Every figure below comes from a historical simulation, run after costs. Simulations are
          not evidence that something works — they are how a strategy qualifies to be tested
          forward, which is the record that counts and which has not matured yet.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>The two jobs, and the bar for each</h2>
        <p style={sub}>
          Each strategy declares whether it is there to make money or to protect against crises, and is judged on the
          matching test. The previous single rule did both jobs badly — it penalised hedges that work and passed
          return-seeking strategies that break in a crisis.
        </p>
        <ul style={{ margin: "10px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 7, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55 }}>
          <li><strong>Return-seeking:</strong> must beat what the best of 22 tested strategies would show by chance; overlap with the rest of the portfolio (excluding itself) under 0.30; that overlap must not spike when the portfolio is losing; no single crisis worse than −25%.</li>
          <li><strong>Crisis hedge:</strong> must be positive in most of the crises it lived through, across at least two. No Sharpe requirement.</li>
          <li>Survivorship-free and point-in-time: universes fixed at the trade date, delisted companies kept and marked at their final traded price, and only companies that could actually be traded — above $1 a share and $1m of daily volume.</li>
          <li>One allocation method is nominated in advance; the others are reported with a statistical penalty for having been tried.</li>
        </ul>
      </div>

      <div style={card}>
        <h2 style={h2}>How they are combined</h2>
        <p style={sub}>
          The nominated allocation method is risk-parity — each strategy sized so it contributes equally to risk. It
          is deliberately <em>not</em> the method that backtested best, because picking the best-performing method
          after the fact is the same error the rules above exist to prevent. No combined performance figure is published:
          none of the return-seeking strategies currently clears the luck bar, and averaging strategies whose individual
          edges are not established does not create one. The protective ones are held on their crisis record.
        </p>
      </div>

      <div style={{ ...card, borderColor: "var(--tone-good-border, var(--border))" }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>The equity strategy</h2>
          <LabelChip label="NO SHORTING" tone="good" />
        </div>
        <p style={sub}>
          The same signal, held long-only and measured against a sector-matched benchmark rather than paired with a
          short leg. This requires no borrowing, so none of the constraints above apply to it.
        </p>
        <div style={{ display: "flex", gap: 26, flexWrap: "wrap", marginTop: 14 }}>
          {/* CORRECTED 2026-08-20. "Survives search 0.97" was the deflated Sharpe at n_trials = 1,
              i.e. computed as though the signal had been specified in advance. At the NINE-variant
              family this page itself cites, it is 0.887 and FAILS the 0.95 bar (0.786 at 22).
              Reporting the n=1 figure under the label "survives search" asserted precisely what the
              measurement denies. */}
          {[["Active return", "2.0%/yr"], ["Alpha vs factors", "1.55%/yr"], ["t-statistic", "2.87"],
            ["Survives search (9 variants)", "0.89 — fails"], ["Active drawdown", "−7.6%"]].map(([k, v]) => (
            <div key={k}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600 }}>{k}</div>
              <div style={{ fontSize: "1.15rem", fontWeight: 800, color: "var(--text)", marginTop: 2 }}>{v}</div>
            </div>
          ))}
        </div>
        <p style={{ ...sub, marginTop: 14, fontSize: "0.8rem" }}>
          <strong style={{ color: "var(--text)" }}>Read this carefully.</strong> −9.2% is the <em>active</em>
          {" "}drawdown — how far it fell behind its benchmark. It is not a hedged product: someone holding it still
          takes the full fall of the stock market underneath, which exceeded −50% in 2008. It is an overlay on an
          equity allocation, not an alternative to one. The result held up when the choice of signal was re-made
          using only information available at each point in time. It does <strong style={{ color: "var(--text)" }}>not</strong>
          {" "}hold up once the nine tested variants are penalised: the deflated-Sharpe probability is 0.89 against a
          0.95 bar, and 0.79 if all 22 candidate strategies are counted. The active return is real and independently
          reproduced; the claim that it beats the search which found it is not established.
        </p>
        <p style={{ ...sub, marginTop: 10, fontSize: "0.8rem" }}>
          <strong style={{ color: "var(--text)" }}>And note the benchmark.</strong> The 2.0%/yr is measured against an
          equal-weight sector-matched comparison group, which is a control, not an index anyone holds. The same holdings&rsquo;
          absolute return was 9.8%/yr over the period against a market that returned 12.4%. Against the market it
          underperformed; against its own universe equal-weighted it selected well. Both are true, and the first is
          the one that matters if the alternative is an index fund.
        </p>
      </div>

      <div style={card}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>Strategies meant to earn — results</h2>
          <LabelChip label="NET OF COST" tone="muted" />
          <LabelChip label="HYPOTHETICAL" tone="warn" />
        </div>
        <p style={sub}>
          These are the strategies whose job is to make money, so each is judged on whether
          its result could have come from luck. <strong style={{ color: "var(--text)" }}>None
          of them currently clears that bar</strong> — the best sits at 0.83 where 0.95 is
          required. They are shown because the tests are run and published either way, not
          because the evidence supports them yet.
        </p>
        <AlphaTable />
      </div>

      <div style={card}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <h2 style={h2}>Strategies meant to protect — results</h2>
          <LabelChip label="JUDGED ON CRISES" tone="muted" />
        </div>
        <p style={sub}>
          These are insurance, and insurance is <em>supposed</em> to lose money in calm markets — so they are judged
          on what they did in the eight named crises since 1998, not on Sharpe. Ranking them by Sharpe would put the
          best of them last: the VIXM sleeve has a negative Sharpe and returned +84% during the COVID crash.
        </p>
        <HedgeTable />
      </div>

      <div style={card}>
        <h2 style={h2}>What the backtests support</h2>
        <p style={sub}>
          Five claims, each with what qualifies it. Where the evidence does not carry a
          claim, that is said rather than softened.
        </p>
        <div style={{ marginTop: 12 }}><HaircutTable /></div>
      </div>

      <details style={card}>
        <summary style={{ cursor: "pointer", listStyle: "revert" }}>
        <h2 style={h2}>Measured to an older standard</h2>
        <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>show</span>
        </summary>
        <p style={sub}>
          These strategies have not been re-run under the four rules above, so their figures
          are optimistic in the same ways and should be read as provisional.
        </p>
        <ul style={{ margin: "10px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.55 }}>
          {NOT_REMEASURED.map(([p, why]) => (
            <li key={p}><code style={{ fontSize: "0.74rem" }}>{p}</code> — {why}</li>
          ))}
        </ul>
      </details>

      <details style={card}>
        <summary style={{ cursor: "pointer", listStyle: "revert" }}>
        <h2 style={h2}>Strategies we tested and dropped</h2>
        <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>show</span>
        </summary>
        <p style={sub}>Strategies that were tested and did not make the book.</p>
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
      </details>

    </section>
  );
}
