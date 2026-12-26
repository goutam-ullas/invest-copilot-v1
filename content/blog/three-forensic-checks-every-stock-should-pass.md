---
title: "Three forensic accounting checks every stock you own should pass"
date: 2026-07-13
author: Project Owner Mahapatra
description: "Beneish, Piotroski, and Altman are three academic forensic scores that retail investors almost never run. Each takes 10 minutes to understand, each has caught real frauds before they were obvious, and each tells you something the consensus headline number cannot."
---

# Three forensic accounting checks every stock you own should pass

In 1999, an accounting professor at Indiana named Messod Beneish published a paper in the *Financial Analysts Journal* titled *"The Detection of Earnings Manipulation."* The paper proposed an eight-variable statistical model for flagging companies whose reported earnings might be manipulated. One of the companies the model flagged that year was Enron. Beneish's M-Score for Enron at the end of fiscal 1999 was -1.89, which classified the company as a likely manipulator. The stock continued to climb for another twelve months. The company filed for bankruptcy in December 2001.

I tell this story not to suggest that Beneish was secretly the only person who saw Enron coming, or that forensic accounting models are crystal balls. They aren't. Beneish's model flags about 76% of true earnings manipulators in academic backtests; it also flags a meaningful percentage of false positives. But it caught something real, two years before everyone else did, by looking at exactly the same public financial statements that thousands of analysts had access to and either didn't compute or didn't take seriously.

This is the central observation about forensic accounting that every retail investor should internalize: the information is public, the methods are published, and almost nobody runs them. Sell-side analysts don't, because their incentives reward access and bullishness over skepticism. Retail platforms don't, because forensic ratios don't show up well in a price chart. Robo-advisors don't, because they're optimizing for diversification, not single-name risk. The set of people actually checking forensic ratios on stocks they own is roughly: a small subset of hedge funds, a smaller subset of forensic accounting researchers, and the people who read papers like Beneish's directly.

It shouldn't be hard to be in that last group. The three scores in this post — Beneish M-Score, Piotroski F-Score, and Altman Z-Score — together take about thirty minutes to understand, run from data on any company's income statement and balance sheet, and have substantial academic backtesting behind them. None of them is a guarantee. Each one is a check that flags something specific.

## Beneish M-Score: is management cooking the books?

The Beneish M-Score asks one question: *given this company's financial statements, how likely is it that the reported earnings are manipulated?* It is a forensic score, not a quality score. A company can have terrible fundamentals and still pass Beneish; it can have great fundamentals and still flag.

The model uses eight ratios computed from comparing the current year's financial statements to the prior year:

1. **DSRI** (Days Sales in Receivables Index) — has receivables grown faster than sales? (Possible channel stuffing or fictitious revenue.)
2. **GMI** (Gross Margin Index) — have gross margins deteriorated? (Possible motive to manipulate.)
3. **AQI** (Asset Quality Index) — has the proportion of non-current, non-PPE assets grown? (Possible capitalization of items that should be expensed.)
4. **SGI** (Sales Growth Index) — has revenue grown unusually fast? (High-growth companies have more pressure and more discretion to manipulate.)
5. **DEPI** (Depreciation Index) — has the depreciation rate slowed? (Possible extension of useful life assumptions to boost reported income.)
6. **SGAI** (SG&A Index) — has SG&A as a percentage of sales increased? (Inefficiency that creates pressure to "manage" earnings.)
7. **LVGI** (Leverage Index) — has leverage increased? (Higher leverage = more pressure to meet debt covenants.)
8. **TATA** (Total Accruals to Total Assets) — are accruals high relative to assets? (Earnings driven by non-cash items rather than cash flow.)

These get combined into a single score via Beneish's published coefficients:

> M = -4.84 + 0.92(DSRI) + 0.528(GMI) + 0.404(AQI) + 0.892(SGI) + 0.115(DEPI) − 0.172(SGAI) + 4.679(TATA) − 0.327(LVGI)

A score above -1.78 classifies the company as a likely manipulator. Below -1.78, the model says it's unlikely. The cutoff is calibrated against academic samples of known manipulators.

What the model actually catches well: companies inflating revenue, capitalizing expenses, extending depreciation lives, and engaging in large accrual-based earnings management. What it catches less well: outright fictional financials (where the inputs themselves are fake) and one-time non-cash impairments that look manipulative but aren't. Enron-style fraud, where revenue and assets were both fabricated, actually did flag — partly because the fabricated growth created absurd ratios like DSRI and SGI.

How to use it as a retail investor: when you own a stock or are considering one, run the M-Score. It takes 10 minutes per company with a spreadsheet and the last two annual filings. If the score is above -1.78, that doesn't mean the company is committing fraud. It means *the financial statements look like the profile of a company that statistically tends to manipulate*. That's a yellow flag worth investigating, not a sell signal. Run the score on a portfolio of 20 stocks and the 2-3 that flag are worth thirty extra minutes of attention each. The cost is one hour; the value is occasionally catching something material before everyone else does.

## Piotroski F-Score: is the fundamental quality improving or deteriorating?

The Piotroski F-Score, published in 2000 by University of Chicago accounting professor Joseph Piotroski, asks a different question: *across nine basic accounting signals, is this company's fundamental position getting better or worse?*

The score is binary for each criterion (1 if yes, 0 if no), and the nine criteria are:

**Profitability (4 criteria)**
1. Positive net income in the current year
2. Positive cash flow from operations in the current year
3. Net income improving year over year
4. Cash flow from operations exceeds net income (high earnings quality)

**Leverage, liquidity, and source of funds (3 criteria)**
5. Long-term debt as a percentage of assets is declining
6. Current ratio is improving
7. No new shares issued in the current year

**Operating efficiency (2 criteria)**
8. Gross margin is improving year over year
9. Asset turnover is improving year over year

Add them up. A score of 8 or 9 indicates a fundamentally healthy and improving business. A score of 0, 1, or 2 indicates a fundamentally deteriorating business. The midrange (3-7) is, statistically, less informative.

Piotroski's original 2000 paper showed that within a universe of value-style stocks (low price-to-book), buying the F-Score 8-9 names and shorting the F-Score 0-2 names produced an excess return of 7.5% annually over a 20-year sample. The strategy worked because the F-Score acts as a quality filter inside the value universe — separating cheap-because-they-deserve-it from cheap-and-improving.

The use case for the F-Score is different from Beneish. Beneish is a fraud-flagging tool; Piotroski is a quality-trajectory tool. A company can have a clean Beneish score and a deteriorating Piotroski — that means the books are honest but the business is getting worse. A company can have a strong Piotroski and a flagging Beneish — fundamentally improving, but possibly cooking the books to make the improvement look better than it is. The combination is more informative than either alone.

What the F-Score catches well: businesses in slow decline (declining margins, increasing leverage, shrinking returns on assets), and conversely, businesses in genuine turnaround (improving metrics across the board). What it doesn't catch: businesses that are stable-but-low-quality (a 5 every year for ten years tells you nothing), and businesses that show one-quarter improvements driven by non-recurring items.

How to use it: any stock you hold for more than a year should have its F-Score tracked annually. A score that moves from 7 to 4 to 2 over three years is a warning the market often takes longer than three years to recognize. Conversely, a score that moves from 3 to 6 to 8 is often a leading indicator of multiple expansion.

## Altman Z-Score: is the company at risk of bankruptcy?

The Altman Z-Score, published in 1968 by NYU finance professor Edward Altman in the *Journal of Finance*, was the original quantitative bankruptcy prediction model. It is the oldest of the three scores in this post and remains the most widely cited. In Altman's original study, the Z-Score correctly predicted bankruptcy in 72% of cases two years before failure.

The formula is simpler than Beneish:

> Z = 1.2(A) + 1.4(B) + 3.3(C) + 0.6(D) + 1.0(E)

Where:
- A = Working capital / Total assets (short-term liquidity)
- B = Retained earnings / Total assets (cumulative profitability)
- C = EBIT / Total assets (operating profitability)
- D = Market value of equity / Book value of total liabilities (market-implied leverage)
- E = Sales / Total assets (asset efficiency)

The interpretation:
- Z > 2.99: "Safe zone" — bankruptcy unlikely
- 1.81 < Z < 2.99: "Grey zone" — caution warranted
- Z < 1.81: "Distress zone" — bankruptcy probability elevated

For non-manufacturing or private firms there are recalibrated versions (Z' and Z''), with different coefficients and cutoffs. For public manufacturing companies, the original formula above is the standard.

The Z-Score is most useful for what it does *not* fire on. The vast majority of large-cap public companies sit comfortably in the safe zone, and an Altman of 4 or 5 isn't telling you anything you didn't already know. The score becomes informative as it deteriorates. A company that historically sat at Z = 4 and is now at Z = 2.5 has moved into the grey zone, and that movement is usually a leading indicator of either credit downgrade, equity raise, or operational restructuring. The score itself doesn't predict any of those things specifically; it tells you the underlying capital structure has weakened enough that one of them becomes substantially more probable.

What Z-Score catches well: classic balance-sheet-driven distress — companies that have leveraged up, lost profitability, or both, to the point where the standard liquidity and solvency math starts breaking. What it doesn't catch: asset-light businesses where the formula's reliance on working capital and asset turnover doesn't fit (software companies, for example), businesses experiencing temporary cash crunches that get resolved through equity raises (it can't see the equity raise coming), and businesses where the fraud is in the inputs themselves (an Enron-style situation would have shown a perfectly fine Z-Score until the moment the fraud was revealed).

How to use it: track Altman annually for any company in your portfolio that carries meaningful debt. Companies with consistent Z above 3 are safe to leave unchecked except when leverage materially changes. Companies that move from safe zone to grey zone deserve a deeper look. Companies in the grey zone moving toward distress are usually two to four quarters from a meaningful equity-impacting event.

## How to use these three together

The three scores answer different questions and complement each other rather than overlap.

| Question you're asking | Score that addresses it |
|---|---|
| Are the financial statements honest? | Beneish M-Score |
| Is the business getting fundamentally better or worse? | Piotroski F-Score |
| Is the capital structure at risk? | Altman Z-Score |

A stock with strong Beneish (-2.5), high Piotroski (8/9), and safe Altman (4+) is a fundamentally healthy business with honest accounting and a stable balance sheet. That doesn't mean it's a good investment — the price still matters — but it means the analytical work can focus on valuation and competitive dynamics rather than on whether the statements you're analyzing are real.

A stock with strong Beneish, low Piotroski (2/9), and grey-zone Altman is a fundamentally weakening business with honest accounting and a deteriorating balance sheet. The numbers are real; the trajectory is bad. The valuation question becomes "how much is this worth on a deteriorating base?" rather than "is this a good company at this price?"

A stock with flagging Beneish (-1.5), strong Piotroski (8/9), and safe Altman is the most interesting combination. The business looks great on the surface but the accounting profile fits the pattern of manipulators. The improving fundamentals might be real — or they might be the manipulation itself. This is where the work pays off, because the market is paying for the strong Piotroski and may not have noticed the Beneish.

## What these scores don't catch

Three structural limitations worth being explicit about:

**They use historical financial statements.** All three scores look at last year and the year before. They cannot anticipate a fraud that begins this quarter. The Wirecard fraud, for example, would not have flagged on Beneish until well into its manipulation period because the fictitious cash balances were within the statistical range of plausible behavior in early years.

**They assume the inputs are real.** If the financial statements themselves are fabricated — not just managed, but invented — all three scores compute on the lie and may show no flag. This is the limitation of every quantitative analysis that depends on company-reported data, and it's why forensic accounting practitioners pair quantitative scores with qualitative checks (auditor changes, related-party transactions, management turnover, whistleblower patterns).

**They are calibrated on historical samples that may not generalize.** Beneish's original sample was US-listed manufacturing and services companies from 1987-1992. Piotroski's was US-listed value stocks from 1976-1996. Altman's was US-listed manufacturing companies from the 1960s. Software companies, asset-light platforms, modern banks, and emerging-market companies may not fit the patterns the models were calibrated against. The scores still produce numbers, but the interpretive guidance ("Z above 3 is safe") may need adjustment for the specific context.

The honest summary: these three scores are a starting filter, not an ending verdict. They flag stocks that deserve more investigation. They do not by themselves tell you to buy or sell anything. Used that way — as a checklist before you commit money and a periodic check on what you already own — they catch a material amount of risk that the sell-side reports, broker research, and consensus headlines don't surface.

## A note on actually running these

The data needed for all three scores is in the standard 10-K filing every public US company files annually. The Beneish calculation requires two years of data. The Piotroski requires two years. The Altman requires one year plus current market data.

Run them in a spreadsheet, or run them in any tool that automates the calculation. Most consumer investing apps don't surface these numbers. A few professional tools (S&P Capital IQ, Bloomberg) do. Most academic papers reference Beneish's original 1999 paper and Piotroski's 2000 paper directly; both are accessible online and worth reading at least once for the original methodology.

The cost of running these three scores once a year, on every stock in a typical 10-25 name portfolio, is two or three hours of work. The value is occasionally catching what the headline numbers miss. Most years, none of your holdings will flag and the exercise will feel pointless. Some years, one will flag and the exercise will save you a meaningful position.

The expected value is positive, even though the per-stock hit rate is low.

---

*This post is educational. None of the calculations or interpretations here constitute investment advice. Past performance does not guarantee future results.*

*Project Owner Mahapatra is the founder of [Dawo](https://dawo.ai), an AI research engine that runs forensic checks like these automatically on every stock you own or are researching. He was previously Head of Marketplace at Uber Eats EMEA. Reach him at contact@example.com.*
