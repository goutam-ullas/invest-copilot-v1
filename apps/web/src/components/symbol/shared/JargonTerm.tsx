"use client";

/**
 * JargonTerm — Phase 7.7f inline glossary wrapper.
 *
 * Wraps a technical label (WACC prem, R/R, multi-method, Fwd P/E, etc.)
 * with a hover tooltip that translates it into plain-English for a lay
 * reader. Rendered as dotted-underlined text so readers know it's
 * hoverable; the underlying element is a span with a native `title`
 * attribute so it works on every platform without extra dependencies.
 *
 * Also exports GLOSSARY — a canonical map of term → definition so
 * callers don't hardcode the same phrasing twice. Prefer
 * `<JargonTerm term="WACC prem" />` (looks up from GLOSSARY) to
 * `<JargonTerm gloss="..." />` (ad-hoc override) so copy stays
 * consistent across the app.
 */

import React from "react";

export const GLOSSARY: Record<string, string> = {
  // Valuation methods
  "multi-method": "Blend of DCF, forward P/E, peer multiples, and sell-side target — weighted by how well each fits this business.",
  "DCF": "Discounted cash flow — projects the company's future free cash flows and values them at today's dollars.",
  "forward P/E": "Price ÷ next-twelve-months earnings per share. Compares what the market pays for a dollar of upcoming profit.",
  "Fwd P/E": "Price ÷ next-twelve-months earnings per share. Compares what the market pays for a dollar of upcoming profit.",
  "peer EBITDA": "Enterprise value ÷ EBITDA, compared to peer-group median. Captures cash-flow-earnings multiple vs competitors.",
  "Peer EBITDA": "Enterprise value ÷ EBITDA, compared to peer-group median. Captures cash-flow-earnings multiple vs competitors.",
  "EV/EBITDA": "Enterprise value ÷ EBITDA — total company value against pre-interest/tax/depreciation earnings.",
  "consensus PT": "Median Wall Street 12-month price target across sell-side analysts covering the stock.",
  "Cons PT": "Median Wall Street 12-month price target across sell-side analysts covering the stock.",
  "Cons EPS": "Consensus next-12-month earnings per share estimate from Wall Street analysts.",
  "PEG": "P/E ratio divided by growth rate. Adjusts the earnings multiple for how fast the company is growing.",
  "reverse DCF": "Solves for the growth rate the market is currently pricing into the stock — then compares it to consensus.",

  // Assumption inputs
  "WACC": "Weighted average cost of capital — the discount rate applied to future cash flows. Higher WACC = less valuable future dollars.",
  "WACC prem": "Extra discount applied to reflect scenario-specific risk. +150bps means the discount rate is 1.5 percentage points higher than the base case.",
  "basis points": "1 basis point = 0.01 percentage points. 100bps = 1%.",
  "bps": "1 basis point = 0.01 percentage points. 100bps = 1%.",
  "CAGR": "Compound annual growth rate — the steady year-over-year rate that would produce the observed start-to-end growth.",
  "terminal growth": "The growth rate Dawo assumes for the company's cash flows in perpetuity beyond the explicit forecast period.",
  "exit multiple": "The valuation multiple Dawo assumes the market will apply to the business at the end of the explicit forecast period.",
  "margin y5": "EBITDA margin Dawo expects 5 years out — reflects the operating leverage path built into the model.",
  "Margin y5": "EBITDA margin Dawo expects 5 years out — reflects the operating leverage path built into the model.",

  // Risk / reward framing
  "R / R": "Risk-to-reward ratio. For every $1 of downside Dawo sees, how many $ of upside. Below 1:1 is unattractive; above 2:1 is compelling.",
  "R/R": "Risk-to-reward ratio. For every $1 of downside Dawo sees, how many $ of upside. Below 1:1 is unattractive; above 2:1 is compelling.",
  "risk/reward": "Risk-to-reward ratio. For every $1 of downside, how many $ of upside — below 1:1 unattractive, above 2:1 compelling.",

  // Scenario framing
  "variant perception": "What Dawo believes the market is missing about this stock — the differentiated view that justifies a non-consensus call.",
  "segment SOTP": "Sum-of-the-parts: value each business segment independently (Mobility, Delivery, Freight) then add them.",
  "aggregate DCF": "Single whole-company DCF — used when the business doesn't have meaningful segment disclosure or the segments are highly integrated.",
  "scenario odds": "Probability Dawo assigns to each of bear/base/bull playing out. Anchored to peer-analog base rates when available.",

  // Evidence and gap
  "auto-approved": "Assumption pulled from sector/peer defaults — Dawo accepted the baseline without overriding.",
  "custom": "Assumption manually overridden by the Lead Analyst with evidence — look at the rationale tooltip for the reasoning.",

  // Business-model classifications (short glosses)
  "platform network effects": "Value compounds as more users + suppliers + merchants join — network effects are the economic moat.",
  "hypergrowth consumer": "Top-line growth is the dominant value driver; margin expansion is a secondary story still years out.",
  "moated cashflow compounder": "Durable competitive advantage plus consistent FCF generation — valuation hinges on ROIC stability.",
  "commodity cyclical": "Revenue and margin swing with the underlying commodity price cycle; timing matters as much as quality.",
  "regulated utility": "Returns capped by regulator allowed rate of return; growth tied to rate base expansion and approved tariffs.",
};

export type JargonTermProps = {
  /** The term as displayed to the user. Looked up in GLOSSARY if `gloss` is absent. */
  term: string;
  /** Override the glossary entry (rare — prefer adding to GLOSSARY). */
  gloss?: string;
  /** Override the visible text. Defaults to `term`. */
  children?: React.ReactNode;
};

export function JargonTerm({ term, gloss, children }: JargonTermProps) {
  const definition = gloss ?? GLOSSARY[term] ?? null;
  const display = children ?? term;

  if (!definition) {
    return <>{display}</>;
  }

  return (
    <span
      title={definition}
      style={{
        textDecoration: "underline dotted",
        textUnderlineOffset: "2px",
        textDecorationColor: "var(--muted)",
        textDecorationThickness: "1px",
        cursor: "help",
      }}
    >
      {display}
    </span>
  );
}
