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
    // Reconciled threshold: original RiskGlossary used 1.2 from
    // practitioner heuristics; we use 1.3 from the academic paper
    // (Choueifaty & Coignard 2008). Difference is small enough to
    // mention both ranges.
    why_it_matters: "Above 1.3 (some texts: 1.2) = strong diversification benefit; 1.0-1.3 = modest; ≤1.0 = holdings move in lockstep.",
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

  // ---------------------------------------------------------------------
  // Phase E1 (2026-05-15) — migrated from analysis/RiskGlossary.tsx so
  // the entire app has a single glossary source. The original
  // RiskGlossary InfoTooltip component now delegates to <Jargon>; its
  // 21 term keys are re-created here verbatim (same key names so
  // existing call sites keep working unchanged).
  //
  // Mapping conventions:
  //   - title  → label (and short, when no obvious abbreviation)
  //   - body   → definition
  //   - example → why_it_matters  (same "practical hook" intent)
  // ---------------------------------------------------------------------
  garch11: {
    label: "GARCH(1,1)",
    short: "GARCH(1,1)",
    definition:
      "A model that lets daily volatility cluster: calm periods stay calm, turbulent periods stay turbulent. We use it instead of assuming volatility is constant.",
    why_it_matters:
      "If your portfolio just had a big move, the next few days are projected with elevated volatility — matching real market behavior.",
    domain: "portfolio_risk",
  },
  merton_jump: {
    label: "Merton jumps",
    short: "Merton jumps",
    definition:
      "An extra component that adds rare, large daily moves (gaps from earnings, macro shocks) on top of the normal simulator. Captures tail risk that a smooth distribution misses.",
    why_it_matters:
      "Roughly 1-2% of simulated days now include a jump-style move, sized from your holdings' own historical tail days.",
    domain: "portfolio_risk",
  },
  student_t: {
    label: "Student-t distribution",
    short: "Student-t",
    definition:
      "A bell-curve-like distribution with heavier tails than a normal distribution. Better matches real equity returns, which have more extreme outcomes than 'normal' would predict.",
    domain: "portfolio_risk",
  },
  t_copula: {
    label: "t-copula",
    short: "t-copula",
    definition:
      "A way of sampling joint extremes — when one asset crashes, others crash too. More realistic than independent or Gaussian-correlated draws for stress periods.",
    domain: "portfolio_risk",
  },
  // The simulation-path interpretation of max drawdown. Distinct from
  // `max_drawdown_perf` (historical realized DD) — same concept, both
  // keys preserved so each use site stays linguistically accurate.
  max_drawdown: {
    label: "Max drawdown",
    short: "Max DD",
    definition:
      "The largest peak-to-trough decline along a path. If your portfolio reached $100k, fell to $78k, and recovered, the max drawdown was 22%.",
    domain: "performance",
  },
  max_dd_p5: {
    label: "5th-percentile max drawdown",
    short: "Max DD (5th)",
    definition:
      "In the worst 5% of simulated paths, this is the typical biggest drop from peak. Ignore the 95% that don't get this bad — focus on the tail.",
    why_it_matters:
      "Max DD (5th) of -22% means: if you fall into the unlucky 5%, expect to drop ~22% from your peak before recovering.",
    domain: "portfolio_risk",
  },
  prob_loss: {
    label: "Probability of loss",
    short: "Prob loss",
    definition:
      "Fraction of simulated paths that finish below where you started. Not 'will you lose money' — it's how often the simulation does over thousands of runs.",
    why_it_matters:
      "Prob loss of 22% = roughly 1 in 5 simulated paths ends below today's value.",
    domain: "portfolio_risk",
  },
  percentile: {
    label: "Percentile",
    short: "Percentile",
    definition:
      "Rank within all simulated outcomes. The 5th percentile = worse than 95% of paths. The 95th percentile = better than 95% of paths.",
    domain: "structural",
  },
  factor_attribution: {
    label: "Factor attribution",
    short: "Factor attribution",
    definition:
      "Splits a stress loss across what's driving it: broad market move, interest-rate sensitivity, and credit-spread sensitivity. Tells you what's actually moving your portfolio, not just that it moved.",
    why_it_matters:
      "A loss that's '85% market, 10% rates, 5% credit' means the broad sell-off did most of the damage; rates and credit added a smaller bite.",
    domain: "portfolio_risk",
  },
  duration: {
    label: "Duration",
    short: "Duration",
    definition:
      "How sensitive a bond's price is to interest-rate changes, in years. A bond with duration 6 loses ~6% if rates rise 1% (100bp).",
    why_it_matters:
      "AGG (D=6) loses ~12% in a 200bp rate spike. TLT (D=17) loses ~34% in the same scenario.",
    domain: "structural",
  },
  credit_duration: {
    label: "Credit duration",
    short: "Credit dur.",
    definition:
      "How sensitive a corporate bond is to credit-spread widening (the extra yield investors demand for taking corporate risk over Treasuries).",
    why_it_matters:
      "HYG has credit duration ~4. If credit spreads widen 250bp in a recession, HYG loses ~10% just from the credit move.",
    domain: "structural",
  },
  crisis_beta_blend: {
    label: "Crisis beta blend",
    short: "Crisis beta",
    definition:
      "In real crashes, even low-beta defensive stocks sell off with the market because cross-asset correlations spike toward 1.0. We pull stress-time betas toward 1.0 to reflect this.",
    why_it_matters:
      "A stock with normal beta 0.5 gets an effective beta of 0.85 in market_crash (with a 0.7 blend).",
    domain: "portfolio_risk",
  },
  fx_beta: {
    label: "FX beta",
    short: "FX beta",
    definition:
      "Sensitivity of an international ETF's USD value to USD strength. When USD rallies, USD-priced foreign holdings lose ground on the conversion alone.",
    why_it_matters:
      "EEM has β_FX ≈ 0.95: a 5% USD rally drags EEM down ~4.75% on the FX dimension before any local equity move.",
    domain: "portfolio_risk",
  },
  rates_bp: {
    label: "Rate move (basis points)",
    short: "Rates (bp)",
    definition:
      "A basis point = 0.01%. 100bp = 1%. Stress scenarios specify how much the 10y Treasury yield is assumed to move (e.g. +200bp = +2% rates).",
    domain: "structural",
  },
  credit_bp: {
    label: "Credit spread move (basis points)",
    short: "Credit (bp)",
    definition:
      "How much the high-yield-vs-investment-grade spread widens. In a recession, this typically widens 200bp+ as risk premiums rise.",
    domain: "structural",
  },
  usd_strength_bp: {
    label: "USD strength move (basis points)",
    short: "USD (bp)",
    definition:
      "Implied USD index move during the scenario. Positive = USD rallies (typical in safe-haven scenarios). Hits international equity holdings on the conversion dimension.",
    domain: "structural",
  },
  monte_carlo: {
    label: "Monte Carlo simulation",
    short: "Monte Carlo",
    definition:
      "Thousands of simulated future paths for your portfolio, each randomly drawn but anchored in your holdings' actual price patterns. Shows the distribution of outcomes, not a single forecast.",
    domain: "portfolio_risk",
  },
  stress_test: {
    label: "Stress test",
    short: "Stress test",
    definition:
      "Applies a defined market shock (e.g. -30% market, +200bp rates) to your specific holdings. Each position takes a tailored hit based on its sensitivities. Shows what would happen IF the scenario occurred — not how likely it is.",
    domain: "portfolio_risk",
  },
  historical_replay: {
    label: "Historical replay",
    short: "Historical replay",
    definition:
      "Re-runs your CURRENT portfolio through the actual daily returns of a past crisis (2008, COVID, dot-com, etc.). Shows what you would have experienced day by day if you'd held this same portfolio back then.",
    domain: "portfolio_risk",
  },
  time_to_recover: {
    label: "Time to recover",
    short: "Recovery",
    definition:
      "Trading days from the worst point back to the pre-event peak. ~21 trading days = 1 month, ~252 = 1 year. Null/none means the window ended before recovery.",
    domain: "performance",
  },

  // ---------------------------------------------------------------------
  // Phase E1 (2026-05-15) — entries authored from inline-prose blocks
  // currently hardcoded in AnalysisTerminal.tsx, PortfolioScreen.tsx,
  // and the analysis result panels. These supplement existing entries
  // with HHI methodology, VaR/CVaR framing, and a few stress-test
  // context terms.
  // ---------------------------------------------------------------------
  hhi_lookthrough: {
    label: "Look-through HHI",
    short: "HHI",
    definition:
      "HHI computed AFTER looking through each ETF into its underlying constituents. An S&P 500 ETF counts as 500 small positions, not one. Reflects your true economic concentration vs ticker-level concentration.",
    why_it_matters:
      "Benchmark: S&P 500 itself has HHI ~50 (extremely diversified). Below 1,000 = well-diversified portfolio. Above 2,500 = very concentrated.",
    domain: "portfolio_risk",
  },
  sector_coverage: {
    label: "Sector coverage",
    short: "Sectors",
    definition:
      "Count of distinct GICS sectors you have meaningful exposure to. Concentrating in 2-3 sectors amplifies sector-specific risk (e.g. all-tech portfolios get hammered in rate-spike regimes).",
    why_it_matters:
      "8-11 sectors = full GICS coverage; 4-7 = moderate concentration; ≤3 = sector-bet portfolio.",
    domain: "portfolio_risk",
  },
  quality_income_composite: {
    label: "Quality & Income composite",
    short: "Quality & Income",
    definition:
      "Dawo composite score combining ROE, EBITDA margin, and cash conversion into a single 0-100 quality read. Sourced from SEC EDGAR fundamentals.",
    why_it_matters: "70+ = strong; 40-70 = mixed; <40 = weak fundamentals.",
    domain: "quality",
  },
  forensic_alerts: {
    label: "Forensic alerts",
    short: "Forensic alerts",
    definition:
      "Automated screening that flags holdings with accounting anomalies (high accruals, weak cash conversion, deteriorating Beneish M-Score, etc.). These are heuristic signals for further research, not legal determinations or accusations of fraud.",
    domain: "forensic",
  },
  factor_tilt: {
    label: "Factor tilt",
    short: "Factor tilt",
    definition:
      "How much your portfolio leans toward known style factors (value, growth, quality, size, momentum) relative to the S&P 500 baseline. A negative Value tilt means your holdings carry higher multiples than the market average — common for quality/growth strategies, not necessarily a problem.",
    why_it_matters: "For absolute valuation health (P/E, P/B levels), use the per-stock metrics. Factor tilts measure RELATIVE positioning.",
    domain: "portfolio_risk",
  },
} as const satisfies Record<string, GlossaryEntry>;

// Phase E1 (2026-05-15) — reconciled threshold note on diversification_ratio.
// The RiskGlossary version cited "above 1.2 well-diversified"; the
// academic lit (Choueifaty & Coignard 2008) uses 1.3 as the
// well-diversified marker for equity baskets. We standardize on 1.3
// since it's the original paper's framing; the threshold difference
// is small enough that we mention both in the why_it_matters string.

export type GlossaryTerm = keyof typeof GLOSSARY;

/**
 * Type-safe getter. Returns `undefined` (not throws) on unknown keys so
 * the Jargon component can gracefully render a fallback rather than crash.
 */
export function getGlossaryEntry(term: string): GlossaryEntry | undefined {
  return (GLOSSARY as Record<string, GlossaryEntry>)[term];
}
