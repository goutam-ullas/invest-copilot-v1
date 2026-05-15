/**
 * Plain-English glossary of financial jargon surfaced anywhere in the
 * Dawo UI. Single source of truth: every (?)-icon hover or info-bubble
 * pulls its definition from here.
 *
 * Phase A (2026-05-15) — initial 30 high-frequency terms covering the
 * valuation grid, headline metrics, forensic checks, and portfolio
 * risk tiles. Risk-analysis terms still live in
 * `analysis/RiskGlossary.tsx` to avoid touching the existing call
 * sites; a future consolidation will move them here too.
 *
 * Definition template (keep tooltips scannable — ~120 chars max):
 *   - What: one-sentence definition in non-finance-major language
 *   - Why it matters: practical interpretation OR a quick reference range
 *
 * Usage:
 *   import { Jargon } from "@/components/shared/Jargon";
 *   <Jargon term="pe_fwd" />          → renders "Fwd P/E ⓘ" with hover
 *   <Jargon term="hhi" label="Conc." /> → override the visible label
 *   <Jargon term="beneish" iconOnly /> → just the ⓘ inline
 */

export type GlossaryDomain =
  | "valuation"
  | "quality"
  | "forensic"
  | "portfolio_risk"
  | "capital"
  | "performance"
  | "structural";

export type GlossaryEntry = {
  /** Full canonical name shown as the tooltip title. */
  label: string;
  /** Short label used when rendered inline next to the (?) icon. */
  short: string;
  /** 1-2 sentence definition for a non-expert reader. */
  definition: string;
  /** Optional one-line "why this matters" interpretation. */
  why_it_matters?: string;
  /** Optional reference range (e.g. "15-25x typical for staples"). */
  range?: string;
  /** Domain bucket — useful for a future /glossary page A-Z. */
  domain: GlossaryDomain;
};

export const GLOSSARY = {
  // ---------------------------------------------------------------------
  // Valuation multiples
  // ---------------------------------------------------------------------
  pe_fwd: {
    label: "Forward P/E",
    short: "Fwd P/E",
    definition:
      "Stock price divided by the next 12 months of expected earnings per share. Lower = cheaper for the earnings the company is expected to generate next year.",
    why_it_matters:
      "Below 15× = relatively cheap; 15-25× = typical for stable growth; above 25× = priced for above-average growth.",
    domain: "valuation",
  },
  pe_ttm: {
    label: "Trailing P/E",
    short: "P/E",
    definition:
      "Stock price divided by the last 12 months of actual earnings per share. Backward-looking — useful for stable businesses but misleading for fast-growing or cyclical names.",
    domain: "valuation",
  },
  ev_ebitda: {
    label: "EV / EBITDA",
    short: "EV/EBITDA",
    definition:
      "Enterprise value (market cap plus debt minus cash) divided by EBITDA. A capital-structure-neutral way to compare profitability across companies with different debt loads.",
    why_it_matters: "10-15× is typical; above 20× signals premium or rich pricing.",
    domain: "valuation",
  },
  ev_revenue: {
    label: "EV / Revenue",
    short: "EV/Rev",
    definition:
      "Enterprise value divided by trailing revenue. Used when the company isn't profitable yet (negative EBITDA), or when comparing growth-stage businesses by scale.",
    domain: "valuation",
  },
  ps_ratio: {
    label: "Price / Sales",
    short: "P/S",
    definition:
      "Market cap divided by revenue. Like EV/Revenue but ignores debt. Quick sanity check on whether a stock is priced for its top line.",
    domain: "valuation",
  },
  p_fcf: {
    label: "Price / Free Cash Flow",
    short: "P/FCF",
    definition:
      "Market cap divided by free cash flow (cash from operations minus capital spending). FCF is harder to manipulate than earnings, so this ratio is often the cleanest valuation check.",
    domain: "valuation",
  },
  peg: {
    label: "PEG Ratio",
    short: "PEG",
    definition:
      "Forward P/E divided by expected earnings growth rate. Adjusts for growth: a 30× P/E growing 30% has a PEG of 1.0 (fair); 30× growing 10% has PEG 3.0 (expensive).",
    why_it_matters: "Below 1.0 = growth at a value price; 1.0-1.5 = fair; above 1.5 = paying up for growth.",
    domain: "valuation",
  },
  fcf_yield: {
    label: "Free Cash Flow Yield",
    short: "FCF Yield",
    definition:
      "Annual free cash flow divided by market cap, shown as a percentage. The 'real' yield an owner could pocket if all FCF were distributed — vs the dividend yield which only counts what's actually paid out.",
    why_it_matters: "Above 5% = rich; 2-5% = healthy; below 2% = thin; negative = burning cash.",
    domain: "valuation",
  },
  div_yield: {
    label: "Dividend Yield",
    short: "Div Yield",
    definition:
      "Annualized dividend per share divided by current stock price. The cash income an investor would collect per dollar invested, before any price appreciation.",
    domain: "valuation",
  },
  dcf: {
    label: "Discounted Cash Flow (DCF)",
    short: "DCF",
    definition:
      "Estimates a stock's intrinsic value by projecting future free cash flows and discounting them back to today. Highly sensitive to growth and discount-rate assumptions.",
    why_it_matters: "Best for stable businesses; less reliable for hyper-growth or cyclical names where assumptions dominate.",
    domain: "valuation",
  },
  reverse_dcf: {
    label: "Reverse DCF",
    short: "Reverse DCF",
    definition:
      "Works the DCF backward: given today's price, what growth rate must the market be assuming? Useful to test whether the current price requires unrealistic future performance.",
    domain: "valuation",
  },
  sotp: {
    label: "Sum of the Parts",
    short: "SOTP",
    definition:
      "Values each business segment separately at appropriate multiples, then adds them up. Reveals hidden value when one division (e.g. AWS inside Amazon) deserves a much higher multiple than the consolidated company gets.",
    domain: "valuation",
  },
  ntm: {
    label: "Next 12 Months",
    short: "NTM",
    definition:
      "Forward-looking window — the next 12 months of estimated earnings or revenue. 'NTM EPS' is sell-side analysts' consensus forecast for the upcoming year.",
    domain: "structural",
  },
  ttm: {
    label: "Trailing 12 Months",
    short: "TTM",
    definition:
      "Backward-looking window — the most recent 12 months of actual reported financials. Removes seasonality without waiting for the next fiscal year-end.",
    domain: "structural",
  },
  cagr: {
    label: "Compound Annual Growth Rate",
    short: "CAGR",
    definition:
      "The steady annual rate that would turn a starting value into an ending value over multiple years. Smooths out year-to-year volatility into one comparable number.",
    range: "5-10% = mature; 10-20% = growth; >20% = hypergrowth (rarely sustainable past 5 years).",
    domain: "structural",
  },

  // ---------------------------------------------------------------------
  // Quality / profitability metrics
  // ---------------------------------------------------------------------
  roe: {
    label: "Return on Equity",
    short: "ROE",
    definition:
      "Net income divided by shareholders' equity. How much profit each dollar of owner-invested capital generates. Sensitive to leverage — a heavily levered business can post a high ROE without being fundamentally efficient.",
    why_it_matters: "Above 15% = strong; 10-15% = decent; below 10% = weak.",
    domain: "quality",
  },
  rotce: {
    label: "Return on Tangible Common Equity",
    short: "ROTCE",
    definition:
      "ROE but excluding goodwill and intangibles from the denominator. Banks and acquisition-heavy companies report this to show returns on hard capital actually at risk.",
    why_it_matters: "For banks: 15%+ is excellent; 10-15% solid; below 10% weak.",
    domain: "quality",
  },
  roic: {
    label: "Return on Invested Capital",
    short: "ROIC",
    definition:
      "Operating profit (after-tax) divided by all capital used in the business (equity plus debt). Best single measure of how efficiently a business turns money into more money, independent of how it's financed.",
    why_it_matters: "Above 15% = great compounder; 10-15% = average; below 10% = destroys value vs cost of capital.",
    domain: "quality",
  },
  ebitda_margin: {
    label: "EBITDA Margin",
    short: "EBITDA Margin",
    definition:
      "EBITDA (earnings before interest, tax, depreciation, amortization) as a percentage of revenue. Approximates operating profitability before financing and accounting choices.",
    domain: "quality",
  },
  operating_margin: {
    label: "Operating Margin",
    short: "Op Margin",
    definition:
      "Operating income divided by revenue. The slice of every revenue dollar that survives core operating costs (excludes interest and taxes).",
    domain: "quality",
  },
  gross_margin: {
    label: "Gross Margin",
    short: "Gross Margin",
    definition:
      "Revenue minus cost of goods sold, divided by revenue. Captures pricing power and unit economics before operating overhead. Software typically 70-90%; manufacturing 25-45%.",
    domain: "quality",
  },
  net_margin: {
    label: "Net Margin",
    short: "Net Margin",
    definition:
      "Net income divided by revenue. The bottom line — what's left for shareholders after every cost. Comparable across industries with the same caveat as ROE about leverage.",
    domain: "quality",
  },

  // ---------------------------------------------------------------------
  // Forensic / accounting-quality
  // ---------------------------------------------------------------------
  beneish_m: {
    label: "Beneish M-Score",
    short: "Beneish M",
    definition:
      "Statistical score (Beneish, 1999) flagging the probability of earnings manipulation. Combines 8 ratios (receivables growth, gross margin trends, accruals, leverage shifts, etc.).",
    why_it_matters: "Above −1.78 = elevated risk of restatement. Below −2.22 = clean. Catches Enron-style accounting flags.",
    domain: "forensic",
  },
  piotroski_f: {
    label: "Piotroski F-Score",
    short: "Piotroski F",
    definition:
      "9-point checklist of fundamental strength (profitability, leverage, operating efficiency). One point per criterion the company passes.",
    range: "7-9 = strong; 4-6 = average; 0-3 = financially weak.",
    domain: "forensic",
  },
  altman_z: {
    label: "Altman Z-Score",
    short: "Altman Z",
    definition:
      "Bankruptcy-prediction score built on 5 ratios (working capital, retained earnings, EBIT, equity, sales — all scaled by assets). Designed for manufacturers; less reliable for asset-light businesses.",
    why_it_matters: "Above 3.0 = safe; 1.8-3.0 = grey zone; below 1.8 = distress risk within 2 years.",
    domain: "forensic",
  },
  accruals_ratio: {
    label: "Accruals Ratio",
    short: "Accruals",
    definition:
      "Net income minus operating cash flow, divided by average assets. Measures how much reported profit is non-cash. High accruals can signal aggressive revenue recognition.",
    why_it_matters: "Above 10% = quality concern; below 5% = clean.",
    domain: "forensic",
  },
  cash_conversion: {
    label: "Cash Conversion Ratio",
    short: "Cash Conversion",
    definition:
      "Free cash flow divided by net income. How efficiently reported profits translate to real cash. Persistently low conversion means earnings exist on paper but not in the bank account.",
    why_it_matters: "Above 1.0 = excellent; 0.7-1.0 = healthy; below 0.5 = cash-quality red flag.",
    domain: "forensic",
  },

  // ---------------------------------------------------------------------
  // Portfolio risk
  // ---------------------------------------------------------------------
  hhi: {
    label: "Herfindahl-Hirschman Index",
    short: "HHI",
    definition:
      "Concentration score computed by summing the squared portfolio weights of each holding (or sector). Higher = more concentrated. A 10-stock equal-weighted portfolio has HHI = 0.10.",
    why_it_matters: "Below 0.10 = well-diversified; 0.10-0.25 = moderate; above 0.25 = concentrated; above 0.40 = single-name dominant.",
    domain: "portfolio_risk",
  },
  var_95: {
    label: "Value at Risk (95%)",
    short: "VaR 95%",
    definition:
      "The loss you'd expect to exceed in only 5% of days. A daily VaR of 2% means: 19 out of 20 days, your portfolio shouldn't lose more than 2%.",
    why_it_matters: "Doesn't tell you HOW BAD the worst 5% gets — that's CVaR.",
    domain: "portfolio_risk",
  },
  cvar_95: {
    label: "Conditional VaR (95%)",
    short: "CVaR 95%",
    definition:
      "Average loss on the days you do exceed the 95% VaR threshold. Captures tail severity: 'when it's a bad day, here's the typical pain.'",
    domain: "portfolio_risk",
  },
  sharpe: {
    label: "Sharpe Ratio",
    short: "Sharpe",
    definition:
      "Excess return over the risk-free rate divided by volatility. Risk-adjusted performance — how much extra return you got per unit of volatility taken on.",
    why_it_matters: "Above 1.0 = good; above 1.5 = excellent; below 0.5 = volatility wasn't rewarded.",
    domain: "performance",
  },
  sortino: {
    label: "Sortino Ratio",
    short: "Sortino",
    definition:
      "Like Sharpe but only penalizes downside volatility. Better for asymmetric strategies (options, momentum) where big up-days shouldn't be 'punished' as risk.",
    domain: "performance",
  },
  max_drawdown_perf: {
    label: "Maximum Drawdown",
    short: "Max DD",
    definition:
      "Largest peak-to-trough decline over the measured period. If a portfolio hit $100k, dropped to $72k, then recovered, max drawdown = 28%.",
    why_it_matters: "What you actually lived through, not an annualized statistic.",
    domain: "performance",
  },
  alpha: {
    label: "Alpha",
    short: "Alpha",
    definition:
      "Return in excess of what a benchmark with the same market exposure (beta) would have delivered. Positive alpha = manager / portfolio added value beyond riding the market.",
    why_it_matters: "Hard to sustain; most alpha disappears after fees and over long periods.",
    domain: "performance",
  },
  beta: {
    label: "Beta",
    short: "Beta",
    definition:
      "Sensitivity to the broad market. Beta 1.0 = moves in line with S&P 500; beta 0.5 = half as volatile; beta 1.5 = 50% more volatile. Doesn't say WHY — just the historical correlation.",
    domain: "portfolio_risk",
  },
  capture_up: {
    label: "Upside Capture Ratio",
    short: "Up Capture",
    definition:
      "What percentage of the benchmark's GAINS the portfolio captures during up-markets. Above 100% means the portfolio beat the benchmark on up days.",
    domain: "performance",
  },
  capture_down: {
    label: "Downside Capture Ratio",
    short: "Down Capture",
    definition:
      "What percentage of the benchmark's LOSSES the portfolio takes during down-markets. Below 100% means the portfolio held up better than the benchmark when markets fell.",
    why_it_matters: "The combination 'high up-capture + low down-capture' = ideal risk-adjusted exposure.",
    domain: "performance",
  },

  // ---------------------------------------------------------------------
  // Capital allocation
  // ---------------------------------------------------------------------
  buyback_yield: {
    label: "Buyback Yield",
    short: "Buyback Yield",
    definition:
      "Net dollar value of share buybacks (minus dilution from new issuance) divided by market cap, annualized. Companion to dividend yield: total cash return to shareholders = div yield + buyback yield.",
    domain: "capital",
  },
  dilution: {
    label: "Share Dilution",
    short: "Dilution",
    definition:
      "Increase in shares outstanding (from stock-based compensation, M&A scrip, or new issuance). Shrinks per-share metrics even when total earnings are flat. Often hidden in 'adjusted' earnings figures.",
    why_it_matters: "Above 3% annual dilution is a quality concern; many tech companies dilute 5-10% via stock comp.",
    domain: "capital",
  },

  // ---------------------------------------------------------------------
  // Phase C (2026-05-15) — additions for AnalysisTerminal and the long tail
  // ---------------------------------------------------------------------
  diversification_ratio: {
    label: "Diversification Ratio",
    short: "Div. Ratio",
    definition:
      "Compares the weighted-average volatility of your individual holdings to the actual volatility of your portfolio. Higher = your holdings' price movements offset each other (true diversification).",
    why_it_matters: "Above 1.3 = strong diversification benefit; 1.0-1.3 = modest; ≤1.0 = holdings move in lockstep.",
    domain: "portfolio_risk",
  },
  volatility: {
    label: "Volatility",
    short: "Volatility",
    definition:
      "Annualized standard deviation of daily returns. Measures how much the portfolio's value swings around its average, regardless of direction. Often used as a proxy for 'risk' in textbooks.",
    why_it_matters: "Below 15% = low; 15-25% = moderate; above 25% = high (typical for individual stocks or growth-heavy portfolios).",
    domain: "performance",
  },
  ytd_return: {
    label: "Year-to-Date Return",
    short: "YTD",
    definition:
      "Total return (price change plus dividends) from January 1 of the current year through today. Includes both realized and unrealized gains.",
    domain: "performance",
  },
  effective_concentration: {
    label: "Effective Concentration",
    short: "Effective Concentration",
    definition:
      "HHI computed after looking THROUGH each ETF into its underlying constituents — so an S&P 500 ETF doesn't count as a single concentrated position, it counts as 500 small ones. Reflects your real economic exposure.",
    why_it_matters: "More accurate than position-level HHI for ETF-heavy portfolios.",
    domain: "portfolio_risk",
  },
  correlation: {
    label: "Correlation",
    short: "Correlation",
    definition:
      "Measures how closely two assets move together. Range −1 to +1. Positive correlation = they rise and fall together; near zero = independent; negative = they move opposite each other (rare in equities).",
    why_it_matters: "Diversification benefit only exists when correlations are below ~0.7. In a crisis, equity correlations spike toward 1.0.",
    domain: "portfolio_risk",
  },
  tracking_error: {
    label: "Tracking Error",
    short: "Tracking Error",
    definition:
      "Annualized standard deviation of the difference between your portfolio's returns and a benchmark's returns. Measures how much your day-to-day path deviates from the benchmark.",
    why_it_matters: "Below 2% = closet indexer; 2-6% = moderately active; above 6% = highly active or concentrated.",
    domain: "performance",
  },
  factor_exposure: {
    label: "Factor Exposure",
    short: "Factor Exposure",
    definition:
      "How much of your portfolio's return pattern is explained by well-known style factors (size, value, momentum, quality, low-volatility). Tells you what tilts you have — even if you didn't intend them.",
    domain: "structural",
  },
  segment_sotp: {
    label: "Segment Sum of Parts",
    short: "Segment SOTP",
    definition:
      "Values each business segment at an appropriate peer multiple (e.g. AWS at a software multiple, retail at a retailer multiple) then sums them. Reveals when consolidated multiples understate a high-quality division.",
    domain: "valuation",
  },
  variant_perception: {
    label: "Variant Perception",
    short: "Variant Perception",
    definition:
      "The specific way Dawo's view differs from the sell-side consensus. Not just bull/bear sentiment — a structural claim about why the market may be wrong (e.g. 'consensus underweights segment X' or 'historical multiple X compresses in a recession').",
    domain: "structural",
  },
  conviction: {
    label: "Conviction",
    short: "Conviction",
    definition:
      "Dawo's confidence in the assessment, on a 0–100 scale. Reflects the quality and convergence of evidence: high conviction = multiple independent signals agree; low = signals are mixed or sparse.",
    why_it_matters: "Above 70 = high; 50-70 = moderate; below 50 = mixed signals.",
    domain: "structural",
  },
  risk_reward: {
    label: "Risk/Reward Ratio",
    short: "R/R",
    definition:
      "How much upside the bull case offers per dollar of downside the bear case implies. R/R of 2.0 = $2 of potential gain for every $1 of potential loss.",
    why_it_matters: "Above 1.5 = favorable; 1.0-1.5 = balanced; below 1.0 = unfavorable risk/reward.",
    domain: "structural",
  },
  time_to_catalyst: {
    label: "Time to Catalyst",
    short: "Time to Catalyst",
    definition:
      "Days until the next concrete event (earnings, FDA decision, contract renewal, etc.) that could resolve the thesis. Short = thesis tested soon; long = patient capital required.",
    domain: "structural",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryTerm = keyof typeof GLOSSARY;

/**
 * Type-safe getter. Returns `undefined` (not throws) on unknown keys so
 * the Jargon component can gracefully render a fallback rather than crash.
 */
export function getGlossaryEntry(term: string): GlossaryEntry | undefined {
  return (GLOSSARY as Record<string, GlossaryEntry>)[term];
}
