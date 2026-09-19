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
  | "structural"
  | "macro";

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
      "Forward Price-to-Earnings ratio — the stock price divided by the next 12 months of expected earnings per share. Lower = you're paying less for each dollar of future profit.",
    why_it_matters:
      "Below 15× = relatively cheap; 15-25× = typical for stable growth; above 25× = priced for above-average growth.",
    domain: "valuation",
  },
  pe_ttm: {
    label: "Trailing P/E",
    short: "P/E",
    definition:
      "Price-to-Earnings ratio — the stock price divided by the last 12 months of actual earnings per share. Backward-looking; useful for stable businesses but misleading for fast-growing or cyclical names.",
    domain: "valuation",
  },
  ev_ebitda: {
    label: "EV / EBITDA",
    short: "EV/EBITDA",
    definition:
      "Enterprise Value divided by EBITDA. EV = market cap + total debt − cash (what it would cost to buy the whole company outright). EBITDA = Earnings Before Interest, Taxes, Depreciation, and Amortization — a proxy for operating cash profit. The ratio compares profitability across companies with different debt loads.",
    why_it_matters: "10-15× is typical; above 20× signals premium or rich pricing.",
    domain: "valuation",
  },
  ev_revenue: {
    label: "EV / Revenue",
    short: "EV/Rev",
    definition:
      "Enterprise Value (market cap + debt − cash) divided by trailing revenue. Used when the company isn't profitable yet (negative EBITDA) or when comparing growth-stage businesses by scale.",
    domain: "valuation",
  },
  ps_ratio: {
    label: "Price / Sales",
    short: "P/S",
    definition:
      "Price-to-Sales ratio — the stock's market cap divided by revenue. Like EV/Revenue but ignores debt. A quick sanity check on whether a stock is priced reasonably relative to its top line.",
    domain: "valuation",
  },
  p_fcf: {
    label: "Price / Free Cash Flow",
    short: "P/FCF",
    definition:
      "Price-to-Free-Cash-Flow ratio — market cap divided by free cash flow (cash from operations minus capital spending). FCF is harder to manipulate than earnings, so this ratio is often the cleanest valuation check.",
    domain: "valuation",
  },
  peg: {
    label: "PEG Ratio",
    short: "PEG",
    definition:
      "Price/Earnings-to-Growth ratio — forward P/E divided by the expected earnings growth rate. Adjusts P/E for growth: a 30× P/E growing 30% has PEG 1.0 (fair); 30× growing 10% has PEG 3.0 (expensive).",
    why_it_matters: "Below 1.0 = growth at a value price; 1.0-1.5 = fair; above 1.5 = paying up for growth.",
    domain: "valuation",
  },
  fcf_yield: {
    label: "Free Cash Flow Yield",
    short: "FCF Yield",
    definition:
      "Free Cash Flow (FCF) divided by market cap, as a percentage. FCF is the cash a business actually generates after running and reinvesting — the 'real' yield an owner could pocket if all of it were distributed, vs the dividend yield which only counts what's actually paid out.",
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
  market_cap: {
    label: "Market Capitalization",
    short: "Mkt Cap",
    definition:
      "The total dollar value of all a company's shares — share price × shares outstanding. The market's price tag for the whole business. 'B' = billion, 'T' = trillion.",
    why_it_matters:
      "Rough size tiers: above $10B = large-cap (established, steadier); $2–10B = mid-cap; below $2B = small-cap (more room to grow, but more volatile).",
    domain: "structural",
  },
  quality_score: {
    label: "Quality Score",
    short: "Quality",
    definition:
      "Dawo's 0–100 composite of a company's financial strength — profitability, margins, balance-sheet health, and cash-flow consistency. Higher means a sturdier, better-run business.",
    why_it_matters: "Above 70 = strong; 40–70 = average; below 40 = weak. A high score doesn't mean the stock is cheap — it means the business is solid.",
    domain: "quality",
  },
  factor_quality: {
    label: "Quality (vs sector)",
    short: "Quality",
    definition:
      "Where this company ranks on financial quality — profitability, margins, balance-sheet health, and cash-flow consistency — against OTHER companies in its own sector. Shown as a band: 'Strong' = top of its sector pack, 'Average' = mid-pack, 'Weak' = bottom.",
    why_it_matters:
      "It's relative, not absolute: 'Weak' means below its sector peers, not that the business is failing. Use it to spot the sturdier names within a group, then open a stock for the full read.",
    domain: "quality",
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
  terminal_growth: {
    label: "Terminal Growth Rate",
    short: "Terminal Growth",
    definition:
      "The rate a company's cash flows are assumed to grow forever, beyond the explicit forecast. A DCF input.",
    why_it_matters: "Should stay at or below long-run economic growth (~2–3%). Anything higher implies the company outgrows the entire economy forever — usually unrealistic.",
    domain: "valuation",
  },
  exit_multiple: {
    label: "Exit Multiple",
    short: "Exit Multiple",
    definition:
      "The valuation multiple (e.g. P/E or EV/EBITDA) applied to the final forecast year to estimate what the business is worth at the end of the projection.",
    why_it_matters: "Market average is roughly 15–18× earnings. A high exit multiple assumes the market will always pay a premium for this stock.",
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
      "Return on Equity — net income divided by shareholders' equity. How much profit each dollar of owner-invested capital generates. Sensitive to leverage: a heavily-borrowed business can post a high ROE without being fundamentally efficient.",
    why_it_matters: "Above 15% = strong; 10-15% = decent; below 10% = weak.",
    domain: "quality",
  },
  rotce: {
    label: "Return on Tangible Common Equity",
    short: "ROTCE",
    definition:
      "Return on Tangible Common Equity — ROE but with goodwill and other intangibles stripped from the denominator. Banks and acquisition-heavy companies report this to show returns on the hard capital actually at risk.",
    why_it_matters: "For banks: 15%+ is excellent; 10-15% solid; below 10% weak.",
    domain: "quality",
  },
  roic: {
    label: "Return on Invested Capital",
    short: "ROIC",
    definition:
      "Return on Invested Capital — after-tax operating profit divided by all capital used in the business (equity + debt). The best single measure of how efficiently a business turns money into more money, independent of how it's financed.",
    why_it_matters: "Above 15% = great compounder; 10-15% = average; below 10% = destroys value vs cost of capital.",
    domain: "quality",
  },
  ebitda_margin: {
    label: "EBITDA Margin",
    short: "EBITDA Margin",
    definition:
      "EBITDA (Earnings Before Interest, Taxes, Depreciation, and Amortization) as a percentage of revenue. Approximates operating profit per dollar of sales, stripping out financing, tax, and non-cash accounting choices so businesses are comparable.",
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
      "Statistical score from finance professor Messod Beneish (1999) that flags the probability of earnings manipulation. Combines 8 ratios — receivables growth, gross margin trends, accruals quality, leverage shifts, etc. — into a single 'M' number. Famously caught Enron a year before it collapsed.",
    why_it_matters: "Above −1.78 = hard flag when all inputs are present; −2.22 to −1.78 = watch zone; below −2.22 = cleaner read.",
    domain: "forensic",
  },
  piotroski_f: {
    label: "Piotroski F-Score",
    short: "Piotroski F",
    definition:
      "9-point fundamental-strength scorecard from Stanford professor Joseph Piotroski. One point each for 9 criteria across profitability (positive net income, growing ROA, etc.), leverage (less debt, more current assets), and operating efficiency (margin and turnover improvements). The 'F' stands for 'fundamentals'.",
    range: "7-9 = strong; 4-6 = average; 0-3 = financially weak.",
    domain: "forensic",
  },
  altman_z: {
    label: "Altman Z-Score",
    short: "Altman Z",
    definition:
      "Bankruptcy-prediction score from NYU professor Edward Altman (1968) — combines 5 financial ratios (working capital, retained earnings, EBIT, equity value, and revenue, each scaled by total assets) into a single Z value. Designed for industrial manufacturers; less reliable for asset-light or financial businesses.",
    why_it_matters: "Above 3.0 = safe; 1.8-3.0 = grey zone; below 1.8 = distress risk within 2 years.",
    domain: "forensic",
  },
  accruals_ratio: {
    label: "Accruals Ratio",
    short: "Accruals",
    definition:
      "Accruals = net income minus operating cash flow (i.e. the non-cash portion of reported profit). Divided by average assets to scale across company sizes. Measures how much earnings sit on paper vs come in as actual cash — high accruals can signal aggressive revenue recognition.",
    why_it_matters: "Above 10% = quality concern; below 5% = clean.",
    domain: "forensic",
  },
  cash_conversion: {
    label: "Cash Conversion Ratio",
    short: "Cash Conversion",
    definition:
      "Free Cash Flow (FCF) divided by net income. Measures how efficiently the profit a company reports on its income statement actually shows up as cash in the bank. Persistently low conversion can mean earnings exist on paper (via accruals, revenue recognition timing, etc.) but aren't translating into real cash.",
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
      "HHI (Herfindahl-Hirschman Index) is a concentration score originally used by antitrust regulators to measure market dominance. We borrow it for portfolios: square each holding's weight, then add them up. Higher = more concentrated in a few names; lower = more spread out. A 10-stock equal-weighted portfolio has HHI = 0.10.",
    why_it_matters: "Below 0.10 = well-diversified; 0.10-0.25 = moderate; above 0.25 = concentrated; above 0.40 = single-name dominant.",
    domain: "portfolio_risk",
  },
  var_95: {
    label: "Value at Risk (95%)",
    short: "VaR 95%",
    definition:
      "VaR (Value at Risk) at 95% confidence is the loss you'd expect to exceed only 5% of the time. Read it as: 'on a typical bad day (the worst 1-in-20), I shouldn't lose more than X.' A daily VaR of 2% means: 19 days out of 20, your portfolio shouldn't drop more than 2%.",
    why_it_matters: "Doesn't tell you HOW BAD the worst 5% gets — that's CVaR's job.",
    domain: "portfolio_risk",
  },
  cvar_95: {
    label: "Conditional VaR (95%)",
    short: "CVaR 95%",
    definition:
      "CVaR (Conditional Value at Risk), also called Expected Shortfall, is the AVERAGE loss on the worst 5% of days — i.e. the days when you do break through your VaR threshold. Where VaR tells you where the bad-day line is, CVaR tells you how bad it gets once you cross that line.",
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
      "A close cousin of the Sharpe ratio (named after Frank Sortino) that only counts downside volatility — big down moves — rather than total volatility. Better for asymmetric strategies (options, momentum) where huge up-days shouldn't be 'punished' as risk.",
    domain: "performance",
  },
  max_drawdown_perf: {
    label: "Maximum Drawdown",
    short: "Max DD",
    definition:
      "Max DD (Maximum Drawdown) is the largest peak-to-trough decline over the measured period. If a portfolio hit $100k, dropped to $72k, then recovered, max drawdown = 28%.",
    why_it_matters: "What you actually lived through, not a smoothed annualized statistic.",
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
      "What percentage of the benchmark's GAINS your portfolio picks up during up-markets. 100% means you matched the benchmark on up days; above 100% means you outperformed; below 100% means you lagged.",
    domain: "performance",
  },
  capture_down: {
    label: "Downside Capture Ratio",
    short: "Down Capture",
    definition:
      "What percentage of the benchmark's LOSSES your portfolio absorbs during down-markets. Below 100% means you held up better than the benchmark when markets fell; above 100% means you fell harder.",
    why_it_matters: "The combination 'high up-capture + low down-capture' is the holy grail — gain most of the upside while absorbing less of the downside.",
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
      "YTD (Year-to-Date) total return — price change plus dividends — from January 1 of the current year through today. Includes both realized and unrealized gains.",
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
  // Scenario-card terminology (2026-05-15) — surfaces the assumptions
  // the Lead Analyst publishes for each bull/base/bear scenario. The
  // labels are intentionally short to fit the compact card grid; the
  // Jargon tooltip carries the full plain-English explanation.
  // ---------------------------------------------------------------------
  scenario_growth_cagr: {
    label: "Growth (CAGR)",
    short: "Growth",
    definition:
      "The Compound Annual Growth Rate Dawo Research assumes for the company's revenue under this scenario. It's the steady annual % growth that, compounded year over year, takes today's revenue to the model's forecast revenue at year 5. Higher growth → more optimistic.",
    why_it_matters:
      "Compare across scenarios: a bull case might assume 15% CAGR, base 8%, bear 2%. The gap shows how much the upside relies on growth holding up.",
    domain: "valuation",
  },
  scenario_margin_y5: {
    label: "Year-5 operating margin",
    short: "Margin Y5",
    definition:
      "The operating margin (operating income ÷ revenue) Dawo Research assumes the company will earn in year 5 of the model. Captures whether the scenario assumes margin expansion (good), maintenance, or compression (bad).",
    why_it_matters:
      "Margin assumptions matter as much as growth. A 'growth at any cost' bull case with declining margins may not actually flow to free cash flow.",
    domain: "valuation",
  },
  scenario_wacc_premium: {
    label: "WACC risk premium",
    short: "WACC premium",
    definition:
      "An adjustment in basis points (1bp = 0.01%) that Dawo Research adds to the base WACC (Weighted Average Cost of Capital) for this scenario. Positive premium = higher discount rate = lower DCF value (more risk assumed). Negative = lower discount rate (less risk, higher value).",
    why_it_matters:
      "Bear cases typically add 100-300bps premium for execution / regulatory / cyclical risk. Bull cases occasionally subtract premium when the LA sees structurally lower risk.",
    domain: "valuation",
  },
  scenario_terminal_growth: {
    label: "Terminal growth rate",
    short: "Terminal g",
    definition:
      "The perpetual annual growth rate assumed BEYOND the model's explicit forecast period (typically year 5). Used in the DCF's terminal-value calculation. Should never exceed long-run GDP growth (~2-3%) — anything higher implies the company eventually grows larger than the global economy.",
    why_it_matters:
      "Small changes here move DCF value a lot. 2% terminal growth → reasonable; 4% → aggressive; 5%+ → unsupportable.",
    domain: "valuation",
  },
  scenario_optionality: {
    label: "Optionality value",
    short: "Optionality",
    definition:
      "Extra per-share value Dawo Research attributes to high-impact opportunities NOT yet in the base model — new product launches, M&A optionality, latent platform value, etc. Surfaced as a dollar-per-share adder on top of the DCF. The accompanying mechanism + magnitude_source show what assumption it's based on.",
    why_it_matters:
      "Optionality should be modest (≤20% of price). Large values signal the thesis depends heavily on unproved upside — handle with care.",
    domain: "valuation",
  },
  peer_multiples_method: {
    label: "Peer multiples method",
    short: "Peer",
    definition:
      "Values the stock by applying the median valuation multiple (typically EV/EBITDA or P/E) from a basket of comparable companies to this company's forecast earnings. The cleanest sanity-check on whether the DCF is anchored to reality — if peers trade at 18× EV/EBITDA and this stock's DCF implies 30×, something deserves scrutiny.",
    why_it_matters:
      "Best when peer set is genuinely comparable. Loses signal when the company is sui generis (NVDA had no real peers for years) or when the whole sector is mispriced.",
    domain: "valuation",
  },
  sell_side_target: {
    label: "Sell-side price target",
    short: "Sell-side",
    definition:
      "The average 12-month price target from professional Wall Street analysts covering this stock (Goldman, Morgan Stanley, etc.). Dawo uses this as one input in the blended valuation — it's the consensus view of human professionals who track the company full-time. The price is the simple average; the LA also weighs analyst dispersion (a tight cluster is more informative than a wide one).",
    why_it_matters:
      "Useful as a sanity check. Wide gap between Dawo and sell-side = either we're seeing something they aren't, or vice versa — read the variant-perception text for the explanation.",
    domain: "valuation",
  },

  // ---------------------------------------------------------------------
  // Evidence & provenance (2026-05-27) — plain-English vocabulary for the
  // per-scenario evidence trail. Surfaced inline (via <Jargon iconOnly>)
  // next to the source groupings + independence line on each ScenarioCard
  // and the page-level Sources & independence panel, so the reader never
  // has to hunt for a legend to understand what each class means.
  // ---------------------------------------------------------------------
  evidence_independent: {
    label: "Independent evidence",
    short: "Independent",
    definition:
      "Information from third parties with no stake in the company's story — Wall Street sell-side research, news reporting, regulators, and peer cross-reads.",
    why_it_matters:
      "The strongest kind of support: nobody here profits from the company looking good, so it's a genuine outside check.",
    domain: "structural",
  },
  evidence_market_derived: {
    label: "Market-derived evidence",
    short: "Market-derived",
    definition:
      "Figures the market itself sets — the live share price, traded valuation multiples, and the consensus of professional forecasts.",
    why_it_matters:
      "Reflects what real buyers and sellers believe today, not a claim made by the company.",
    domain: "structural",
  },
  evidence_company_reported: {
    label: "Company-reported evidence",
    short: "Company-reported",
    definition:
      "The company's own filings, guidance, and disclosures (10-K/10-Q, earnings calls, investor decks).",
    why_it_matters:
      "Useful but self-interested — management chooses how to frame it, so we test these figures rather than take them at face value.",
    domain: "structural",
  },
  evidence_model_derived: {
    label: "Model-derived evidence",
    short: "Dawo's models",
    definition:
      "Numbers produced by Dawo's own models — the DCF valuation, peer regressions, and stress tests.",
    why_it_matters:
      "Internally consistent and transparent, but it's our own work, not outside corroboration.",
    domain: "structural",
  },
  independence_ratio: {
    label: "Independence ratio",
    short: "Independence",
    definition:
      "The share of the evidence behind a scenario (or the whole analysis) that is independent or market-derived, rather than company-reported or model-derived.",
    why_it_matters:
      "Higher = the view leans on outside checks instead of the company's own narrative. Low independence is a flag to dig deeper, not necessarily wrong.",
    domain: "structural",
  },
  base_rate: {
    label: "Base rate",
    short: "Base rate",
    definition:
      "The starting probability before any company-specific judgment — how often stocks in situations like this one have historically gone up, held, or fallen.",
    why_it_matters:
      "Anchors the odds in history rather than a hunch, so a single optimistic or pessimistic read can't run away with the probabilities.",
    domain: "structural",
  },
  probability_tilt: {
    label: "Probability tilt",
    short: "Tilt",
    definition:
      "How far the analyst moved the odds away from the historical base rate, based on this specific company's evidence. The move is capped so it can't override the historical anchor.",
    why_it_matters:
      "Large tilts should be backed by independent evidence — otherwise the odds are just an opinion dressed up as a forecast.",
    domain: "structural",
  },
  percentage_points: {
    label: "Percentage points (pp)",
    short: "pp",
    definition:
      "The plain arithmetic difference between two percentages. Moving the odds from 30% to 35% is a change of 5 percentage points (5pp) — not a 5% change.",
    why_it_matters:
      "Keeps probability shifts unambiguous: '5pp' means the same thing whether the starting point was 10% or 80%.",
    domain: "structural",
  },

  price_probability_chart: {
    label: "Price probability chart",
    short: "Price probability",
    definition:
      "A simulation of thousands of possible future prices for this stock, plotted as a curve. Where the curve is tall, that price is more likely; where it's flat, that price is unlikely. The vertical 'Now' line is the current price. Markers show: 'Low end' (worst 1-in-10 outcomes are below this), 'Most likely' (the median — half of outcomes are above, half below), and 'High end' (best 1-in-10 outcomes are above this).",
    why_it_matters:
      "Two peaks (a bimodal curve) means outcomes cluster around two distinct cases — typically base + bull. The dip between is real low-probability space, not missing data.",
    domain: "valuation",
  },
  price_target_horizon: {
    label: "Price target horizon",
    short: "12-mo target",
    definition:
      "Our price targets follow the sell-side standard convention: 12-month horizon. The blended target mixes methods with different implicit horizons — DCF reflects present-value 'fair value' (no fixed horizon), while Forward P/E, peer comps, and sell-side consensus methods are explicitly 12-month forward. Read the headline as: 'where the stock should trade once the thesis assumptions are accepted by the market — typically within 12 months.'",
    why_it_matters:
      "A specific timing question — 'when will this play out?' — is better answered by the thesis-test horizon (next earnings / FDA / contract event) shown as the ⚡ chip on the ribbon.",
    domain: "valuation",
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
      "Max DD (Maximum Drawdown) is the largest peak-to-trough decline along a path. If your portfolio reached $100k, fell to $78k, and later recovered, the max drawdown was 22%.",
    domain: "performance",
  },
  max_dd_p5: {
    label: "5th-percentile max drawdown",
    short: "Max DD (5th)",
    definition:
      "Across thousands of simulated future paths, this is the size of the biggest peak-to-trough drop in the worst 5% of outcomes. Ignore the 95% that don't get this bad — this number is the tail risk to plan around.",
    why_it_matters:
      "Max DD (5th) of −22% means: if you land in the unlucky 5%, expect to drop ~22% from your peak before recovering.",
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
      "HHI (Herfindahl-Hirschman Index) is a concentration score — originally used by antitrust regulators to measure market dominance, now borrowed for portfolios: square each holding's weight, then add them up. Higher = more concentrated in a few names. 'Look-through' means we compute it AFTER expanding each ETF into its underlying stocks, so an S&P 500 ETF counts as 500 small positions rather than one big one. Reflects your true economic concentration, not just ticker-level concentration.",
    why_it_matters:
      "Benchmark: the S&P 500 itself has HHI ~50 (extremely diversified). Below 1,000 = well-diversified portfolio. Above 2,500 = very concentrated.",
    domain: "portfolio_risk",
  },
  sector_coverage: {
    label: "Sector coverage",
    short: "Sectors",
    definition:
      "Count of distinct GICS sectors (the 11-way classification used by S&P and MSCI — Tech, Financials, Healthcare, etc.) you have meaningful exposure to. Concentrating in only 2-3 sectors amplifies sector-specific risk (e.g. all-tech portfolios get hammered in rate-spike regimes).",
    why_it_matters:
      "8-11 sectors = full GICS coverage; 4-7 = moderate concentration; ≤3 = sector-bet portfolio.",
    domain: "portfolio_risk",
  },
  quality_income_composite: {
    label: "Quality & Income composite",
    short: "Quality & Income",
    definition:
      "Dawo composite score combining ROE (Return on Equity), EBITDA margin, and cash conversion into a single 0-100 quality read. Sourced from SEC EDGAR fundamentals filings.",
    why_it_matters: "70+ = strong; 40-70 = mixed; below 40 = weak fundamentals.",
    domain: "quality",
  },
  forensic_alerts: {
    label: "Forensic alerts",
    short: "Forensic alerts",
    definition:
      "Automated screening that flags holdings with accounting anomalies — high accruals (gap between paper profit and cash), weak cash conversion, deteriorating Beneish M-Score, etc. These are heuristic warning signals for further research, NOT legal determinations or accusations of fraud.",
    domain: "forensic",
  },
  factor_tilt: {
    label: "Factor tilt",
    short: "Factor tilt",
    definition:
      "How much your portfolio leans toward well-known style factors (value, growth, quality, size, momentum) relative to the S&P 500 baseline. A negative Value tilt means your holdings carry higher valuation multiples than the market average — common for quality/growth strategies, not necessarily a problem.",
    why_it_matters: "For absolute valuation health (P/E, P/B levels), use the per-stock metrics. Factor tilts measure RELATIVE positioning vs the benchmark.",
    domain: "portfolio_risk",
  },

  // ---------------------------------------------------------------------
  // Phase E5 (2026-05-15) — performance attribution, structural building
  // blocks, and product wrappers (ETF/NAV). These were missing from the
  // glossary entirely; TWR/MWR in particular were rendered as native
  // `title=""` tooltips on the portfolio performance chart.
  // ---------------------------------------------------------------------
  twr: {
    label: "Time-Weighted Return",
    short: "TWR",
    definition:
      "TWR (Time-Weighted Return) measures portfolio performance independently of when you added or withdrew cash. It strips out the effect of contribution timing, so it answers 'how well did my investments perform?' rather than 'how well did I do, including the timing of when I put money in?'",
    why_it_matters: "TWR is the apples-to-apples way to compare your performance vs benchmarks like the S&P 500.",
    domain: "performance",
  },
  mwr: {
    label: "Money-Weighted Return",
    short: "MWR",
    definition:
      "MWR (Money-Weighted Return), also called IRR (Internal Rate of Return), accounts for the timing AND size of every deposit and withdrawal. It answers 'what return did my actual dollars earn?' — including credit/blame for whether you added cash before a rally or after a drop.",
    why_it_matters: "Use MWR to judge your investing DECISIONS (including timing); use TWR to judge your INVESTMENTS' performance.",
    domain: "performance",
  },
  wacc: {
    label: "Weighted Average Cost of Capital",
    short: "WACC",
    definition:
      "WACC (Weighted Average Cost of Capital) is the blended rate of return a company must earn to satisfy ALL its investors — equity holders and debt holders combined, weighted by how much capital each provides. Used as the discount rate in DCF valuations: a higher WACC means future cash flows are worth less today.",
    why_it_matters: "Typical range: 7-10% for stable large-caps; 10-13% for growth/cyclicals; 13%+ for distressed or highly speculative names.",
    domain: "valuation",
  },
  ev: {
    label: "Enterprise Value",
    short: "EV",
    definition:
      "EV (Enterprise Value) is what it would cost to buy the entire company outright: market cap + total debt − cash on the balance sheet. Unlike market cap, EV reflects the price an acquirer would actually pay (you take on the debt, you get to use the cash).",
    why_it_matters: "EV is the right numerator for valuation ratios that compare to operating profit (EV/EBITDA, EV/Revenue) because those denominators are before financing costs.",
    domain: "valuation",
  },
  ebitda: {
    label: "Earnings Before Interest, Taxes, Depreciation & Amortization",
    short: "EBITDA",
    definition:
      "EBITDA = Earnings Before Interest, Taxes, Depreciation, and Amortization. A cash-profit proxy that strips out three sources of accounting noise: how the business is financed (interest), what tax bracket it's in (taxes), and non-cash accounting charges for ageing assets (D&A). Lets you compare core operating profitability across companies with different debt loads and asset structures.",
    why_it_matters: "Critics call it 'earnings before the bad stuff' — D&A reflects real capital being spent, so always cross-check with free cash flow.",
    domain: "quality",
  },
  etf: {
    label: "Exchange-Traded Fund",
    short: "ETF",
    definition:
      "ETF (Exchange-Traded Fund) is a basket of stocks (or bonds, commodities, etc.) that trades on an exchange like a single stock. Most ETFs track an index — e.g. SPY tracks the S&P 500, so buying one share gives you fractional ownership of all 500 companies. Cheap, tax-efficient, and an easy way to diversify.",
    domain: "structural",
  },
  nav: {
    label: "Net Asset Value",
    short: "NAV",
    definition:
      "NAV (Net Asset Value) is the per-share value of a fund's underlying holdings: total assets − total liabilities, divided by shares outstanding. For ETFs, the market price usually tracks NAV closely (within a few basis points); a persistent gap is called a premium or discount.",
    domain: "structural",
  },

  // ---------------------------------------------------------------------
  // Macro overlay — categories
  // ---------------------------------------------------------------------
  macro_rates: {
    label: "Rates",
    short: "Rates",
    definition:
      "Government bond yields and central-bank policy rates. The 'risk-free rate' anchor for every stock's discount rate — when rates rise, future cash flows are worth less today, so growth stocks compress.",
    why_it_matters: "10Y Treasury is the global benchmark; central-bank rates (Fed, ECB, BoE, BoJ) set the front end.",
    domain: "macro",
  },
  macro_credit: {
    label: "Credit",
    short: "Credit",
    definition:
      "Corporate-bond risk premia — how much extra yield investors demand to lend to companies vs governments. Widening spreads = market expects more defaults.",
    why_it_matters: "HY OAS above 6% historically flags recession stress; below 3% signals complacency.",
    domain: "macro",
  },
  macro_cycle: {
    label: "Cycle",
    short: "Cycle",
    definition:
      "Forward-looking indicators that flag where in the business cycle we are: recession probability, yield curve shape, leading economic index.",
    domain: "macro",
  },
  macro_growth: {
    label: "Growth",
    short: "Growth",
    definition:
      "Realized economic output growth: GDP, industrial production, retail sales. Backward-looking but anchors earnings expectations.",
    domain: "macro",
  },
  macro_inflation: {
    label: "Inflation",
    short: "Inflation",
    definition:
      "Year-over-year change in consumer or producer prices. Drives central-bank policy and erodes nominal returns.",
    why_it_matters: "Most central banks target ~2% CPI; sustained readings above 3% trigger tightening cycles.",
    domain: "macro",
  },
  macro_labor: {
    label: "Labor",
    short: "Labor",
    definition:
      "Employment and wage indicators: unemployment, jobless claims, payrolls. Tight labor markets fuel inflation; loose ones flag recession.",
    domain: "macro",
  },
  macro_consumer: {
    label: "Consumer",
    short: "Consumer",
    definition:
      "Consumer demand pulse: retail sales, sentiment, real disposable income. ~70% of US GDP is consumer spending.",
    domain: "macro",
  },
  macro_activity: {
    label: "Activity",
    short: "Activity",
    definition:
      "Business-activity surveys (ISM Manufacturing & Services PMI). Above 50 = expansion, below 50 = contraction.",
    domain: "macro",
  },
  macro_cross_asset: {
    label: "Cross-Asset",
    short: "Cross-Asset",
    definition:
      "Markets outside equities that signal global risk appetite: oil, the dollar, gold, copper, FX rates, volatility.",
    domain: "macro",
  },
  macro_debt: {
    label: "Debt",
    short: "Debt",
    definition:
      "Aggregate leverage indicators (government, corporate, household). High levels constrain future policy space.",
    domain: "macro",
  },
  macro_geopolitics: {
    label: "Geopolitics",
    short: "Geopolitics",
    definition:
      "Quantitative measures of policy uncertainty and geopolitical risk based on news-text analysis.",
    domain: "macro",
  },

  // ---------------------------------------------------------------------
  // Macro overlay — specific indicators (the acronym terms)
  // ---------------------------------------------------------------------
  macro_dgs10: {
    label: "10-Year Treasury Yield",
    short: "10Y Treasury",
    definition:
      "Yield on the 10-year US Treasury note. The benchmark long-term US 'risk-free rate' that anchors every DCF discount rate globally.",
    why_it_matters: "Rising yields compress growth-stock multiples; falling yields lift them. Historical norm: 3-5%.",
    domain: "macro",
  },
  macro_t10y2y: {
    label: "Yield Curve (10Y − 2Y)",
    short: "Curve 10Y-2Y",
    definition:
      "Spread between 10-year and 2-year Treasury yields. When negative ('inverted'), short-term rates exceed long-term rates — a classic recession-warning signal.",
    why_it_matters: "Every US recession since 1970 was preceded by a 10Y-2Y inversion 6-18 months prior.",
    domain: "macro",
  },
  macro_fedfunds: {
    label: "Fed Funds Rate",
    short: "Fed Funds",
    definition:
      "The target overnight rate set by the US Federal Reserve. Sets the floor for all other US short-term rates.",
    domain: "macro",
  },
  macro_vix: {
    label: "VIX — Volatility Index",
    short: "VIX",
    definition:
      "Forward-looking 30-day implied volatility of the S&P 500, derived from option prices. Often called the 'fear gauge'.",
    why_it_matters: "Below 15 = complacent; 15-25 = normal; above 30 = panic. Spikes typically mark short-term lows.",
    domain: "macro",
  },
  macro_hy_oas: {
    label: "High-Yield OAS",
    short: "HY OAS",
    definition:
      "Option-Adjusted Spread for the US High-Yield (junk-bond) index — the extra yield investors demand vs Treasuries to compensate for default risk.",
    why_it_matters: "Below 3% = complacent; 3-5% = normal; above 6% = stress; above 8% = recession-style.",
    domain: "macro",
  },
  macro_recproba: {
    label: "Recession Probability (NY Fed)",
    short: "Recession Prob.",
    definition:
      "Smoothed 12-month-ahead US recession probability from the New York Fed, derived from the yield curve.",
    why_it_matters: "Above 30% historically marks elevated risk; readings above 40% have preceded every modern US recession.",
    domain: "macro",
  },
  macro_dxy: {
    label: "Dollar Index (DXY/DTWEXBGS)",
    short: "DXY",
    definition:
      "Trade-weighted US dollar value vs a basket of foreign currencies. A stronger dollar hurts US exporters and dollar-denominated commodities.",
    domain: "macro",
  },
  macro_gpr: {
    label: "Geopolitical Risk Index",
    short: "GPR",
    definition:
      "Daily geopolitical-risk index based on news-text analysis (Caldara & Iacoviello). Spikes during wars, terror events, and major diplomatic crises.",
    domain: "macro",
  },
  macro_lei: {
    label: "Leading Economic Index",
    short: "LEI",
    definition:
      "Composite of 10 forward-looking US indicators (manufacturing orders, building permits, claims, etc.) compiled by the Conference Board.",
    why_it_matters: "Sustained year-over-year decline historically precedes recession by 6-12 months.",
    domain: "macro",
  },
  macro_ism_pmi: {
    label: "ISM PMI",
    short: "ISM PMI",
    definition:
      "Purchasing Managers' Index — monthly survey of supply-chain managers' new orders, production, employment, and inventories.",
    why_it_matters: "Above 50 = expansion; below 50 = contraction; below 45 = recession-style stress.",
    domain: "macro",
  },
  macro_cpi: {
    label: "CPI (Consumer Price Index)",
    short: "CPI",
    definition:
      "Year-over-year change in a basket of consumer prices. The headline inflation measure central banks target.",
    domain: "macro",
  },
  macro_erp: {
    label: "Equity Risk Premium",
    short: "ERP",
    definition:
      "Extra return investors demand for holding equities vs risk-free bonds. Dawo proxies this from HY credit spreads — higher spreads = higher ERP = higher discount rates.",
    domain: "macro",
  },
  macro_wacc: {
    label: "WACC (Weighted-Average Cost of Capital)",
    short: "WACC",
    definition:
      "The blended discount rate for a company's future cash flows, weighting equity and debt costs. Dawo computes a live WACC per symbol using the local risk-free rate + ERP from credit spreads.",
    why_it_matters: "WACC is the most sensitive DCF input — a 100 bps change can move fair value by 15-25%.",
    domain: "macro",
  },
  macro_regime: {
    label: "Macro Regime",
    short: "Regime",
    definition:
      "Dawo's automated classification of where the economy sits in the business cycle, based on curve, credit, growth, and labor signals. Four states: expansion, late_cycle, recession, recovery.",
    why_it_matters: "Drives sector elasticity in scenarios — defensives outperform in recession, cyclicals in recovery.",
    domain: "macro",
  },
  macro_elasticity: {
    label: "Sector Macro Elasticity",
    short: "Elasticity",
    definition:
      "How sensitive a sector's earnings are to the macro cycle. Cyclicals (Industrials, Financials, Materials) = 1.0×; Defensives (Staples, Utilities, Healthcare) ≈ 0.3×.",
    why_it_matters: "Used to compute portfolio-level macro exposure vs the S&P 500 benchmark.",
    domain: "macro",
  },

  // ---------------------------------------------------------------------
  // News events
  // ---------------------------------------------------------------------
  news_event_severity: {
    label: "News Event Severity",
    short: "Severity",
    definition:
      "Dawo's classifier rates each material news event as low / medium / high / severe based on the magnitude and persistence of the implied earnings impact. Only high+ events feed Dawo Research's scenario weights, and shifts are capped at ±15pp so a single headline can't whipsaw a thesis.",
    why_it_matters:
      "Severe = recession-sized shock (tariffs, war, major guidance cut). High = quarter-mover. Below high = surfaced for awareness only.",
    domain: "macro",
  },
  event_type_geopolitical: {
    label: "Geopolitical Event",
    short: "Geopolitical",
    definition:
      "Wars, sanctions, election shocks, sovereign crises. Drives risk-off rotations (energy + defense up; cyclicals down) and elevates the cross-asset GPR Index.",
    domain: "macro",
  },
  event_type_macro_pivot: {
    label: "Macro Pivot",
    short: "Macro pivot",
    definition:
      "A discrete shift in central-bank stance, fiscal policy, or major macro indicator (e.g. ECB cut announcement, US debt-ceiling deal, surprise NFP print). Often the proximate cause of regime-level repricing.",
    domain: "macro",
  },
  event_type_regulatory_action: {
    label: "Regulatory Action",
    short: "Regulatory",
    definition:
      "Tariffs, fines, antitrust decisions, export controls, drug approvals/denials. Surface area is huge — these are the most-frequent severe events in modern markets.",
    domain: "macro",
  },
  event_horizon_impact: {
    label: "Horizon Impact (Days)",
    short: "Horizon",
    definition:
      "How long the classifier estimates the event will materially affect earnings. Dawo uses this to time-decay the event's weight: a 30-day-horizon event has zero weight by day 31. Prevents stale shocks from dragging today's verdict.",
    domain: "macro",
  },
  regional_rotation: {
    label: "Regional Rotation (Relative Strength)",
    short: "Regional rotation",
    definition:
      "Each non-US region's ETF total return minus SPY's over the same window — measured in percentage points. Positive = region outperforming US. Dawo proxies regional flow via EZU (Eurozone), EWU (UK), EWJ (Japan), FXI (China) — free-tier substitute for the paid EPFR feed.",
    why_it_matters:
      "Coincident signal: capital has already moved. Useful for confirming a regional thesis or flagging where the market has rotated; not a leading indicator of where it will go next.",
    domain: "macro",
  },
  consensus_dispersion: {
    label: "Consensus Dispersion",
    short: "Dispersion",
    definition:
      "How much Wall Street analysts disagree on this stock's earnings forecast. Measured as the spread between the highest and lowest EPS estimate divided by the average.",
    why_it_matters:
      "Below 0.15 = tight agreement (reliable consensus); 0.15–0.30 = moderate spread; above 0.30 = wide disagreement (earnings harder to predict).",
    domain: "valuation",
  },
  consensus_conviction_composite: {
    label: "Consensus Conviction",
    short: "Conviction",
    definition:
      "A composite score combining analyst coverage depth, estimate dispersion, revision breadth, and beat/miss history into a single high/medium/low label.",
    why_it_matters:
      "Strong evidence = many analysts, broad agreement, directional revisions, consistent beats. Thin evidence = thin coverage or wide disagreement.",
    domain: "valuation",
  },
  superinvestor: {
    label: "Tracked Investors",
    short: "Super-investors",
    definition:
      "Well-known institutional investors (Berkshire Hathaway, Pershing Square, Third Point, etc.) whose quarterly 13F filings Dawo tracks. When multiple famous investors hold a stock — especially recently adding — it’s a credibility signal.",
    why_it_matters:
      "Not a buy signal on its own — 13F filings are 45 days old and famous investors are wrong too. Useful confirmation when other signals align.",
    domain: "structural",
  },
  macd: {
    label: "MACD",
    short: "MACD",
    definition:
      "Moving Average Convergence Divergence — measures the relationship between two exponential moving averages of price (12-day and 26-day). Bullish cross = momentum turning positive; bearish cross = turning negative.",
    why_it_matters:
      "Bullish crossover + rising histogram = accelerating upward momentum. Bearish crossover = momentum fading.",
    domain: "quality",
  },
  bollinger_bands: {
    label: "Bollinger Bands",
    short: "Bollinger",
    definition:
      "A volatility envelope around a 20-day moving average, set at 2 standard deviations. %B measures where the current price sits within the bands (0 = lower band, 1 = upper). A ‘squeeze’ means the bands are unusually narrow.",
    why_it_matters:
      "Squeeze = low volatility, move building. %B above 1.0 = price breaking above the upper band (strong momentum or overbought).",
    domain: "quality",
  },
  obv: {
    label: "On-Balance Volume",
    short: "OBV",
    definition:
      "A running tally of volume: adds volume on up days, subtracts on down days. Shows whether buying or selling pressure dominates, independent of price direction.",
    why_it_matters:
      "OBV divergence from price is a classic warning — when price rises but OBV falls, the trend may not be sustainable.",
    domain: "quality",
  },
  stochastic: {
    label: "Stochastic Oscillator",
    short: "Stochastic",
    definition:
      "Compares the closing price to the high-low range over the last 14 days. %K above 80 = overbought (price near top of recent range); below 20 = oversold (near bottom).",
    why_it_matters:
      "Oversold + confirming signals = potential bounce setup. Overbought doesn’t mean ‘sell’ — strong trends stay overbought for weeks.",
    domain: "quality",
  },
  pivot_levels: {
    label: "Pivot Support & Resistance",
    short: "Pivot S/R",
    definition:
      "Mathematical levels derived from yesterday’s high, low, and close. The pivot is their average; S1 is support below, R1 is resistance above. Traders watch these as zones where buying or selling pressure clusters.",
    domain: "quality",
  },
  policy_stance: {
    label: "Central-Bank Policy Stance",
    short: "Policy stance",
    definition:
      "Dawo classifies each Fed/ECB/BoE/BoJ/PBoC speech with Haiku and assigns a hawkish-dovish score on [-1, +1]. Positive = hawkish (rate hikes, restrictive); negative = dovish (rate cuts, accommodation); near zero = neutral / data-dependent. The displayed value is a recency-weighted average over the last 30 days.",
    why_it_matters:
      "Leading signal: central-bank language typically shifts 1-3 weeks before rate decisions price in fully. Dovish drift at the ECB in late 2024 preceded the 2025 EU rally; hawkish drift at the Fed in early 2024 led the bond sell-off.",
    domain: "macro",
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

/**
 * Proactive chat glossary auto-linking (2026-06-02).
 *
 * A HAND-CURATED display-form → glossary-key list. We intentionally do NOT
 * auto-derive from every label/short — ambiguous keys ("beta", "alpha", bare
 * "PE") would false-match common English. Every entry here is an unambiguous
 * term that, when it appears in assistant prose, is safe to wrap with a hover
 * definition. Add only terms whose display form can't collide with ordinary words.
 */
const CHAT_AUTOLINK_TERMS: Array<[string, GlossaryTerm]> = [
  ["Forward P/E", "pe_fwd"], ["forward P/E", "pe_fwd"],
  ["P/E ratio", "pe_ttm"], ["P/E", "pe_ttm"],
  ["EV/EBITDA", "ev_ebitda"], ["EV / EBITDA", "ev_ebitda"], ["EV/Revenue", "ev_revenue"],
  ["P/S", "ps_ratio"], ["P/FCF", "p_fcf"], ["PEG ratio", "peg"], ["PEG", "peg"],
  ["FCF yield", "fcf_yield"], ["free cash flow yield", "fcf_yield"],
  ["dividend yield", "div_yield"], ["reverse DCF", "reverse_dcf"], ["DCF", "dcf"],
  ["sum-of-parts", "sotp"], ["CAGR", "cagr"],
  ["ROIC", "roic"], ["ROTCE", "rotce"], ["ROE", "roe"],
  ["EBITDA margin", "ebitda_margin"], ["operating margin", "operating_margin"],
  ["gross margin", "gross_margin"], ["net margin", "net_margin"],
  ["Beneish M-Score", "beneish_m"], ["Beneish M", "beneish_m"],
  ["Piotroski F-Score", "piotroski_f"], ["Piotroski", "piotroski_f"],
  ["Altman Z-Score", "altman_z"], ["Altman Z", "altman_z"],
  ["accruals ratio", "accruals_ratio"], ["cash conversion", "cash_conversion"],
  ["HHI", "hhi"], ["CVaR", "cvar_95"], ["VaR", "var_95"],
  ["Sharpe ratio", "sharpe"], ["Sortino ratio", "sortino"], ["max drawdown", "max_drawdown_perf"],
  ["buyback yield", "buyback_yield"], ["diversification ratio", "diversification_ratio"],
  ["tracking error", "tracking_error"],
];

let _chatGlossaryCache: { regex: RegExp; map: Map<string, GlossaryTerm> } | null = null;

/**
 * Build (memoized) a matcher for chat auto-linking: a global regex over the
 * curated display forms (longest-first so "Forward P/E" wins over "P/E"), and a
 * display→key map. Lookarounds exclude word-char/slash neighbors so we never
 * match inside a larger token (e.g. "P/E" inside "AP/Es" or "VaR" inside "CVaR").
 */
export function getChatGlossaryMatcher(): { regex: RegExp; map: Map<string, GlossaryTerm> } {
  if (_chatGlossaryCache) return _chatGlossaryCache;
  const map = new Map<string, GlossaryTerm>();
  for (const [display, key] of CHAT_AUTOLINK_TERMS) {
    if (getGlossaryEntry(key)) map.set(display, key);
  }
  const displays = [...map.keys()].sort((a, b) => b.length - a.length);
  const escaped = displays.map((d) => d.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(?<![\\w/])(${escaped.join("|")})(?![\\w/])`, "g");
  _chatGlossaryCache = { regex, map };
  return _chatGlossaryCache;
}
