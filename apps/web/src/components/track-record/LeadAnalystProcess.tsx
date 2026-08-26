"use client";

/**
 * LeadAnalystProcess — plain description of the Lead Analyst per-symbol pipeline.
 *
 * Sourced from the actual code: services/api/app/engines/lead_analyst.py (the seven-stage
 * MANDATORY tool sequence in the system prompt), analyst_tools.py (the tool set), and CLAUDE.md's
 * "Lead Analyst v2" section. Describes what the pipeline does, not how good it is. Tokens only.
 */

import React from "react";

const card: React.CSSProperties = {
  padding: "22px 24px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
};
const h2: React.CSSProperties = { fontSize: "1.05rem", fontWeight: 800, margin: 0 };
const sub: React.CSSProperties = { marginTop: 8, fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 };
const th: React.CSSProperties = { padding: "8px 12px", fontWeight: 600, whiteSpace: "nowrap", textAlign: "left", verticalAlign: "top" };
const td: React.CSSProperties = { padding: "10px 12px", verticalAlign: "top", lineHeight: 1.55 };

const STAGES: [string, string, string][] = [
  ["1", "Understand the symbol",
    "Declare the business model, the primary value drivers, and which valuation methods fit this company — and which will mislead, and why. The framework is set before any numbers are run."],
  ["2", "Build scenarios",
    "Bear, base, and bull cases, each with a named catalyst and its mechanism (e.g. a specific approval, a margin inflection, a segment ramp)."],
  ["3", "Value each scenario",
    "A custom DCF plus forward P/E and peer multiples for each scenario. A reverse DCF back-solves the growth the market is currently pricing; a sum-of-parts segment model is used when the company reports segments."],
  ["4", "Stress test",
    "Scenario stress across the bear/base/bull bundle, with an optional per-assumption tornado ranking. Required before the report can be finalized."],
  ["5", "Cross-signal check",
    "Insider activity, forensic-accounting flags, momentum, short interest, and options positioning read together, to surface patterns a single signal would miss."],
  ["6", "Reconcile, challenge, and score",
    "Reconcile discrepancies between the valuation methods; run an adversarial bear challenge AND a bull champion (both required); then a six-dimension scorecard — valuation, quality, momentum, consensus, risk, optionality — whose vote count sets the suggested view."],
  ["7", "Finalize",
    "The final assessment must match the scorecard unless overridden with a stated reason, and must say what the market appears to be missing — tied to named catalysts — along with a risk/reward ratio and how long the catalyst is expected to take."],
];

export function LeadAnalystProcess() {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 20, marginBottom: 32 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>How Dawo analyses a company</h2>
        {/* Rewritten 2026-08-26. The previous version said "one model (currently
            Claude Opus) works through a fixed, staged pipeline", which was wrong
            twice over: several models do different parts of the job, and the
            valuation arithmetic is not a model at all. Naming a specific model
            was also a promise to keep this page in step with a config value it
            has no way of tracking — so it describes the shape of the work
            instead, which is the part that stays true. */}
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          Every company gets the same analysis: the same stages, in the same order, whatever
          the company. The valuation itself is arithmetic, not a language model — the discounted
          cash flow, the multiples, the peer regression and the forensic-accounting checks are
          ordinary code, and they produce the same number twice from the same inputs.
        </p>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          Language models do the parts that are genuinely reading and judgement, and more than
          one is involved because the jobs are not alike. Pulling the risks, guidance and
          commitments out of a filing or an earnings call is careful extraction, and runs on
          smaller, faster models. Weighing what all of it means — choosing the assumptions,
          arguing the bear case against the bull case, and settling on a view — is the hard part,
          and runs on the most capable model available. We do not publish which model does which,
          because that changes as better ones ship and a page naming them would be out of date
          before it was useful.
        </p>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          The output is an Undervalued / Fairly valued / Overvalued assessment with a conviction
          score, bear, base and bull price scenarios, and a stated view on what the market may be
          missing. It is an assessment of value, not an instruction to buy or sell.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>The pipeline</h2>
        <p style={sub}>A seven-stage sequence. Each stage has defined inputs and outputs; stages are not skipped.</p>
        <div style={{ marginTop: 14, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem", minWidth: 520 }}>
            <thead>
              <tr style={{ color: "var(--muted)" }}>
                <th style={{ ...th, paddingLeft: 0, width: 28 }}>#</th>
                <th style={th}>Stage</th>
                <th style={{ ...th, paddingRight: 0 }}>What it does</th>
              </tr>
            </thead>
            <tbody>
              {STAGES.map(([n, stage, desc]) => (
                <tr key={n} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ ...td, paddingLeft: 0, fontWeight: 800, color: "var(--accent-text, #4ea1d3)" }}>{n}</td>
                  <td style={{ ...td, fontWeight: 700, color: "var(--text)", whiteSpace: "normal", minWidth: 150 }}>{stage}</td>
                  <td style={{ ...td, paddingRight: 0, color: "var(--muted)" }}>{desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div style={card}>
        <h2 style={h2}>Coverage and refresh</h2>
        <ul style={{ margin: "10px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 7, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55 }}>
          <li>The same pipeline runs for every symbol — there is no tiered analysis depth.</li>
          <li>
            Re-analysis is event-driven: a re-run is triggered by an earnings report, a price move of ≥10%, a new SEC
            filing (10-K / 10-Q / 8-K), an estimate revision, or an analyst rating change.
          </li>
          <li>
            Inputs are point-in-time: SEC filings, FMP consensus estimates and segments, price history, and earnings
            transcripts, extracted into forward signals before the analyst runs.
          </li>
          <li>Research, not advice: the assessment is not personalized and is not a recommendation to buy or sell.</li>
        </ul>
      </div>
    </section>
  );
}
