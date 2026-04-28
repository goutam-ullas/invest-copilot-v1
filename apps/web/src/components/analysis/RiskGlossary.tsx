"use client";

import { useState } from "react";

/**
 * Phase 7.55-E1 — Plain-English glossary + InfoTooltip for the risk panels.
 *
 * Every Phase A-D risk concept that surfaces to the user (GARCH, t-copula,
 * max drawdown, factor attribution, duration, etc.) gets a 1-2 sentence
 * non-finance-major definition + a simple example. Render anywhere with:
 *
 *     <InfoTooltip term="max_drawdown" />
 *     <InfoTooltip term="garch11" label="GARCH(1,1)" />
 *
 * The hover/click target is a small (?) icon next to the term.
 */

export type GlossaryTerm =
  | "garch11"
  | "merton_jump"
  | "student_t"
  | "t_copula"
  | "max_drawdown"
  | "max_dd_p5"
  | "prob_loss"
  | "percentile"
  | "factor_attribution"
  | "duration"
  | "credit_duration"
  | "crisis_beta_blend"
  | "fx_beta"
  | "rates_bp"
  | "credit_bp"
  | "usd_strength_bp"
  | "monte_carlo"
  | "stress_test"
  | "historical_replay"
  | "diversification_ratio"
  | "time_to_recover";

const GLOSSARY: Record<GlossaryTerm, { title: string; body: string; example?: string }> = {
  garch11: {
    title: "GARCH(1,1)",
    body: "A model that lets daily volatility cluster: calm periods stay calm, turbulent periods stay turbulent. We use it instead of assuming volatility is constant.",
    example: "If your portfolio just had a big move, the next few days are projected with elevated volatility — matching real market behavior.",
  },
  merton_jump: {
    title: "Merton jumps",
    body: "An extra component that adds rare, large daily moves (gaps from earnings, macro shocks) on top of the normal simulator. Captures tail risk that a smooth distribution misses.",
    example: "Roughly 1-2% of simulated days now include a jump-style move, sized from your holdings' own historical tail days.",
  },
  student_t: {
    title: "Student-t distribution",
    body: "A bell-curve-like distribution with heavier tails than a normal distribution. Better matches real equity returns, which have more extreme outcomes than 'normal' would predict.",
  },
  t_copula: {
    title: "t-copula",
    body: "A way of sampling joint extremes — when one asset crashes, others crash too. More realistic than independent or Gaussian-correlated draws for stress periods.",
  },
  max_drawdown: {
    title: "Max drawdown",
    body: "The largest peak-to-trough decline along a path. If your portfolio reached $100k, fell to $78k, and recovered, the max drawdown was 22%.",
  },
  max_dd_p5: {
    title: "5th-percentile max drawdown",
    body: "In the worst 5% of simulated paths, this is the typical biggest drop from peak. Ignore the 95% that don't get this bad — focus on the tail.",
    example: "Max DD (5th) of -22% means: if you fall into the unlucky 5%, expect to drop ~22% from your peak before recovering.",
  },
  prob_loss: {
    title: "Probability of loss",
    body: "Fraction of simulated paths that finish below where you started. Not 'will you lose money' — it's how often the simulation does over thousands of runs.",
    example: "Prob loss of 22% = roughly 1 in 5 simulated paths ends below today's value.",
  },
  percentile: {
    title: "Percentile",
    body: "Rank within all simulated outcomes. The 5th percentile = worse than 95% of paths. The 95th percentile = better than 95% of paths.",
  },
  factor_attribution: {
    title: "Factor attribution",
    body: "Splits a stress loss across what's driving it: broad market move, interest-rate sensitivity, and credit-spread sensitivity. Tells you what's actually moving your portfolio, not just that it moved.",
    example: "A loss that's '85% market, 10% rates, 5% credit' means the broad sell-off did most of the damage; rates and credit added a smaller bite.",
  },
  duration: {
    title: "Duration",
    body: "How sensitive a bond's price is to interest-rate changes, in years. A bond with duration 6 loses ~6% if rates rise 1% (100bp).",
    example: "AGG (D=6) loses ~12% in a 200bp rate spike. TLT (D=17) loses ~34% in the same scenario.",
  },
  credit_duration: {
    title: "Credit duration",
    body: "How sensitive a corporate bond is to credit-spread widening (the extra yield investors demand for taking corporate risk over Treasuries).",
    example: "HYG has credit duration ~4. If credit spreads widen 250bp in a recession, HYG loses ~10% just from the credit move.",
  },
  crisis_beta_blend: {
    title: "Crisis beta blend",
    body: "In real crashes, even low-beta defensive stocks sell off with the market because cross-asset correlations spike toward 1.0. We pull stress-time betas toward 1.0 to reflect this.",
    example: "A stock with normal beta 0.5 gets an effective beta of 0.85 in market_crash (with a 0.7 blend).",
  },
  fx_beta: {
    title: "FX beta",
    body: "Sensitivity of an international ETF's USD value to USD strength. When USD rallies, USD-priced foreign holdings lose ground on the conversion alone.",
    example: "EEM has β_FX ≈ 0.95: a 5% USD rally drags EEM down ~4.75% on the FX dimension before any local equity move.",
  },
  rates_bp: {
    title: "Rate move (basis points)",
    body: "A basis point = 0.01%. 100bp = 1%. Stress scenarios specify how much the 10y Treasury yield is assumed to move (e.g. +200bp = +2% rates).",
  },
  credit_bp: {
    title: "Credit spread move (basis points)",
    body: "How much the high-yield-vs-investment-grade spread widens. In a recession, this typically widens 200bp+ as risk premiums rise.",
  },
  usd_strength_bp: {
    title: "USD strength move (basis points)",
    body: "Implied USD index move during the scenario. Positive = USD rallies (typical in safe-haven scenarios). Hits international equity holdings on the conversion dimension.",
  },
  monte_carlo: {
    title: "Monte Carlo simulation",
    body: "Thousands of simulated future paths for your portfolio, each randomly drawn but anchored in your holdings' actual price patterns. Shows the distribution of outcomes, not a single forecast.",
  },
  stress_test: {
    title: "Stress test",
    body: "Applies a defined market shock (e.g. -30% market, +200bp rates) to your specific holdings. Each position takes a tailored hit based on its sensitivities. Shows what would happen IF the scenario occurred — not how likely it is.",
  },
  historical_replay: {
    title: "Historical replay",
    body: "Re-runs your CURRENT portfolio through the actual daily returns of a past crisis (2008, COVID, dot-com, etc.). Shows what you would have experienced day by day if you'd held this same portfolio back then.",
  },
  diversification_ratio: {
    title: "Diversification ratio",
    body: "How much your holdings' diversification reduces risk vs. holding them individually. Above 1.2 is generally considered well-diversified; below 1.0 means correlations are too high.",
  },
  time_to_recover: {
    title: "Time to recover",
    body: "Trading days from the worst point back to the pre-event peak. ~21 trading days = 1 month, ~252 = 1 year. Null/none means the window ended before recovery.",
  },
};


type TooltipProps = {
  term: GlossaryTerm;
  label?: string;          // text shown next to the (?) icon; defaults to glossary title
  inline?: boolean;        // render as inline-block (true) vs flex (false)
  iconOnly?: boolean;      // suppress the visible label, show only the (?)
};

export function InfoTooltip({ term, label, inline = true, iconOnly = false }: TooltipProps) {
  const [open, setOpen] = useState(false);
  const def = GLOSSARY[term];
  if (!def) return null;
  const display = iconOnly ? null : (label ?? def.title);

  return (
    <span
      style={{
        display: inline ? "inline-block" : "inline-flex",
        position: "relative",
        verticalAlign: "middle",
      }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      {display && <span style={{ marginRight: 4 }}>{display}</span>}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`What is ${def.title}?`}
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 14,
          height: 14,
          fontSize: "0.6rem",
          fontWeight: 600,
          background: "rgba(255,255,255,0.06)",
          border: "1px solid rgba(255,255,255,0.15)",
          color: "var(--muted)",
          borderRadius: "50%",
          cursor: "help",
          padding: 0,
          verticalAlign: "middle",
        }}
      >
        ?
      </button>
      {open && (
        <span
          role="tooltip"
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            left: 0,
            zIndex: 100,
            width: 280,
            padding: "10px 12px",
            background: "var(--panel-bg, #1a1d22)",
            border: "1px solid rgba(255,255,255,0.12)",
            borderRadius: 6,
            boxShadow: "0 8px 24px rgba(0,0,0,0.4)",
            fontSize: "0.78rem",
            fontWeight: 400,
            lineHeight: 1.5,
            color: "var(--text)",
            textTransform: "none",
            letterSpacing: "normal",
          }}
        >
          <div style={{ fontWeight: 600, marginBottom: 4, color: "var(--text)" }}>
            {def.title}
          </div>
          <div style={{ color: "var(--muted)" }}>{def.body}</div>
          {def.example && (
            <div style={{
              marginTop: 6,
              paddingTop: 6,
              borderTop: "1px solid rgba(255,255,255,0.08)",
              fontSize: "0.74rem",
              fontStyle: "italic",
              color: "rgba(255,255,255,0.55)",
            }}>
              {def.example}
            </div>
          )}
        </span>
      )}
    </span>
  );
}


/**
 * Pre-styled methodology card for the top of each risk result panel.
 * One-shot 2-3 line plain-English explainer. Pair with `<InfoTooltip>`s
 * inline in the body for jargon terms.
 */
export function MethodologyCard({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        padding: "10px 12px",
        margin: "0 0 16px",
        background: "rgba(99, 102, 241, 0.06)",
        border: "1px solid rgba(99, 102, 241, 0.18)",
        borderRadius: 6,
        fontSize: "0.83rem",
        color: "var(--muted)",
        lineHeight: 1.5,
      }}
    >
      <div style={{
        fontSize: "0.66rem",
        textTransform: "uppercase",
        letterSpacing: "0.08em",
        color: "rgba(99, 102, 241, 0.85)",
        fontWeight: 600,
        marginBottom: 4,
      }}>
        How this works
      </div>
      {children}
    </div>
  );
}


/**
 * Subtle italic interpretation line shown directly under a raw number,
 * translating it into plain English ("22 of 100 paths ended in a loss").
 */
export function Interpretation({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: "0.74rem",
      color: "rgba(255, 255, 255, 0.55)",
      fontStyle: "italic",
      marginTop: 2,
      lineHeight: 1.4,
    }}>
      {children}
    </div>
  );
}
