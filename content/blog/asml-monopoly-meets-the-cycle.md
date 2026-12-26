---
title: "ASML at €685: when a monopoly meets a cycle"
date: 2026-06-29
author: Project Owner Mahapatra
description: "ASML has no competitor in EUV. It also sells into the most cyclical capital equipment market in technology. The valuation question is which of those facts dominates over the next three years."
---

# ASML at €685: when a monopoly meets a cycle

ASML is one of the cleanest businesses in technology. It is the only company in the world that makes extreme-ultraviolet lithography machines, the equipment needed to manufacture every leading-edge chip TSMC, Samsung, and Intel produce. The competitive moat is not a matter of degree. Nikon and Canon, the closest historical competitors, gave up serious R&D on EUV more than a decade ago. China is trying to build a domestic alternative; the most credible Western estimates put that effort at least eight years from commercial competitiveness, and likely longer.

That is the easy half of the analysis. The hard half is that ASML sells into the most cyclical capital equipment market in technology, and the market often prices the stock as if the cycle is the only thing that matters.

This post decomposes the valuation question into the two arguments that actually drive the answer: the secular argument (EUV monopoly + service revenue compounding + sovereign chip-fab buildout) and the cyclical argument (memory recovery timing + China export overhang + customer capex digestion). The current price implies a specific balance between those two. I think the balance is roughly right, with fatter tails than the Street is pricing.

I hold a position. I have held ASML for two years. I have been wrong about the cycle timing more than once.

*Numbers below are as of late June 2026. The live valuation, current price, and updated scenario probabilities are at [dawo.ai/symbol/ASML](https://dawo.ai/#symbol/ASML).*

## Where the current price sits

ASML trades at €685 per share, market cap roughly €270 billion. Trailing twelve-month revenue is €28.4 billion, gross margin 51.4%, operating margin 30.8%, and free cash flow €7.9 billion. The balance sheet carries €4.2 billion in net cash. By every standard quality screen, this is an elite business: ROIC north of 40%, customer concentration in the largest and most strategically important manufacturers in the world, and a backlog (€36 billion as of last reporting) that gives unusual revenue visibility for capital equipment.

The current multiple is roughly 34x forward earnings, which is high for a name that gets categorized as semi-cap. It is roughly in line with where ASML traded through 2022-2023 and below the 2024 peak of 45x at the height of AI-capex euphoria. The market is paying a premium for the moat; the question is whether the moat is wide enough to justify it through a full cycle.

A two-stage DCF anchored at the current price implies the company needs to grow free cash flow at roughly 15% annually for the next decade, then settle into 3% perpetual growth. That is below the consensus growth rate (consensus is around 17-18% for the next 5 years) and well below ASML's own stated long-term revenue ambition (€44-60 billion by 2030, which implies 10-15% revenue CAGR with margin expansion). So the current price is, if anything, slightly cautious relative to management's own framing.

The interesting structural fact: ASML's installed-base service revenue (which is recurring, high-margin, and grows roughly with the installed base of EUV machines) is now around 25% of total revenue, up from 15% a decade ago. That mix shift is the single most underappreciated part of the long-term story. Equipment sales are lumpy; service is not. Each EUV machine that ships into TSMC or Samsung becomes a 20-year service annuity. By 2030, on management's own roadmap, service could be 35-40% of revenue. That changes what kind of business this is. A monopoly hardware company with 40% recurring service revenue trades closer to a software multiple than a cap-eq multiple. The Street isn't fully crediting this shift in the multiple yet.

## The scenario triad

I land on a probability-weighted expected value of **€820**, with the distribution decomposed as:

| Scenario | Target | Probability | Implied return from €685 |
|---|---|---|---|
| Bear | €450 | 24% | -34% |
| Base | €820 | 45% | +20% |
| Bull | €1,080 | 31% | +58% |
| **Probability-weighted** | **€820** |  | **+20%** |

The math: €450 × 0.24 + €820 × 0.45 + €1,080 × 0.31 = €812. Rounded to €820 as the central case.

That is a meaningfully more conservative skew than my NVDA view (where I was at +51%). ASML is a higher-quality business in some ways (the moat is more durable, the customer base is more strategically captive) but it is also closer to mid-cycle on its own demand pattern, and the optionality skew is narrower because no single catalyst comparable to NVDA's sovereign-AI tailwind exists for ASML.

**Bear (€450, 24%).** Wafer-fab equipment spending stays soft through 2027 as memory recovery disappoints and logic customers push out capacity additions on macro caution. China export controls tighten further, taking ASML's China revenue from the current ~22% to below 10%. High-NA EUV ramps slower than expected as customers test the technology cautiously and find yield issues at first production. Backlog conversion slows; revenue stays below €30 billion through 2027. Multiple compresses to ~22x as the market reprices ASML as a cyclical name without the secular premium.

**Base (€820, 45%).** Memory recovery materializes through 2026 H2 into 2027. Logic spending stays steady on TSMC's 2nm ramp. China revenue stabilizes at 12-15% (the current restriction set, not worse). High-NA EUV ramps at a measured pace — six to eight tools shipped in 2027, into HVM by 2028. Service revenue grows ~12% annually as the installed base compounds. Revenue reaches €37 billion by 2028, gross margin holds at 53%, operating margin expands modestly on operating leverage. Multiple holds at 32-34x.

**Bull (€1,080, 31%).** Three things go right simultaneously: memory cycle inflects sharply in 2026 H2 (HBM demand pulls in CapEx), High-NA adoption accelerates as TSMC commits to a faster A14/A10 ramp, and the sovereign chip-fab buildout (US CHIPS, EU Chips Act, Japan's Rapidus) creates a second demand layer that hasn't fully landed in models. Service revenue mix accelerates past 30%. Revenue approaches €44 billion by 2028 — at the low end of management's own 2030 guidance, two years early. Multiple expands to 38-40x as the market re-categorizes ASML toward the software-like compounder framing.

Consensus, for reference, has ASML's average price target at €890 with a Buy/Hold split of 27 Buys / 13 Holds / 1 Sell among 41 analysts. I'm at €820 — somewhat below consensus on the central tendency but with a meaningful bull weight that consensus does not seem to carry. The Street is mostly in the base case range with thin tails on either side.

## Where I differ from consensus

The Street's distribution looks like €890 with roughly 70% base / 15% bear / 15% bull. Mine is €820 with 24% bear / 45% base / 31% bull. Same general territory, very different shape. Two specific places I disagree:

**The bear weight is higher than consensus because I take the China cliff-edge more seriously.** The current China revenue (~22%) is mostly DUV (deep ultraviolet) tools, which are still permitted under existing export controls. If the US tightens to restrict DUV as well — which has been telegraphed and is actively under review — ASML loses roughly half of its current China revenue effectively immediately. Consensus seems to assume this either doesn't happen or happens slowly enough to be absorbed by demand elsewhere. I think there's a 30-40% chance of meaningful DUV restrictions inside 18 months, and the absorption argument depends on memory and logic both recovering simultaneously, which is asking a lot of the cycle.

**The bull weight is higher than consensus because sovereign capacity is materially under-modeled.** TSMC Arizona, Samsung Texas, Intel Ohio, Japan's Rapidus, Germany's Magdeburg facility — these are real demand events that consensus revenue models treat as add-ons to organic customer demand. They're not add-ons; they're additive capacity that requires ASML equipment regardless of whether logic demand grows from organic sources. If even half of announced sovereign capacity materializes on the announced timelines, that's an incremental €15-25 billion of equipment demand over 2026-2030 that consensus has not fully priced. The bull case requires this to materialize on schedule.

The combined result: I'm slightly below consensus on the central value but wider on both tails. Practically, this means a position in ASML deserves both more conviction in volatility (it will move sharply on news in either direction over the next 18 months) and slightly less in directional expected return than consensus suggests.

## The bear case worth taking seriously

The bear case I worry about is not the one that headlines argue about. The China overhang is real but already partially in the price. The cycle is real but somewhat ASML's friend on the way out (every cycle they have come back stronger because the moat hasn't moved).

The bear case that concerns me is *technology timing on High-NA*.

ASML's growth from 2027 onward depends meaningfully on High-NA EUV — the next-generation tool that costs nearly twice the current EUV machine and enables sub-2nm production. The current generation EUV is now mature; the unit economics for ASML are well-understood. High-NA is not. The first customer tool was shipped to Intel in 2024 and has been in qualification since. TSMC has signaled cautious adoption; Samsung is even more cautious. If the High-NA ramp slips by 2-3 years because customers cannot make the economics work — yield, throughput, cost-per-wafer — ASML's late-decade revenue trajectory takes a meaningful hit, and the multiple comes down.

Signals I would track:
- TSMC's stated High-NA tool count for 2027 and 2028 (currently fuzzy)
- First-pass yield reports from Intel on High-NA at the 18A node
- Samsung's High-NA capex commitment (currently absent from explicit guidance)
- ASML's own High-NA order book conversion rate (lots ordered, few in HVM)

None of these are firing red yet. But the gap between "ordered" and "in volume production" on High-NA is wider than the Street is currently assuming, and a slipped High-NA ramp is the version of the bear case I find most plausible.

The bear case I am *least* worried about is "China builds its own EUV." Building EUV requires the entire Western photonics, materials, and software supply chain that ASML has assembled over 30 years. Carl Zeiss's optics are not replicable in five years. The IMS Nanofabrication mask-writing tools are not replicable in five years. The Cymer light sources are not replicable in five years. The Chinese effort is real but is a 10-15 year project at minimum, and probably longer. Within the time horizon that matters for an ASML position today, it is not the threat.

## The bull case worth taking seriously

The bull case is structural: ASML is in the middle of a mix shift from being a cyclical capital equipment company to being a recurring-revenue technology platform. Equipment sales remain the bulk of revenue today, but service grows with the installed base, and the installed base has been compounding for 15 years. By 2030, if ASML hits the low end of management's revenue range and service tracks at the implied trajectory, the company will look much more like a software business with hardware leverage than a hardware business with service trailing.

The market does not price this transition. It still trades ASML on near-term wafer-fab equipment estimates, and discounts the service revenue at the same multiple as the equipment revenue. If service breaks out and starts being valued on its own — at, say, 8-10x revenue rather than 4-5x — that alone is several hundred basis points of multiple expansion without any change in the underlying business.

The catalyst for that re-rating is not a single event. It is a slow recognition over 2-3 years as service grows from 25% to 30% to 35% of total revenue, with each quarterly print pushing the recurring-revenue percentage higher and forcing analysts to update their models. The bull case is essentially that the multiple expands to reflect a business mix that is already changing.

The bull case I find *least* compelling is "AI capex never slows." AI capex will slow, eventually, the way every major capex wave slows. ASML's bull case does not need AI capex to continue at current pace forever. It needs the High-NA transition to land and the service mix to compound. Those are independent of any single end-market thesis.

## What would change my mind

**Toward more bearish:** China DUV restrictions formally announced within six months. Two consecutive quarters of order book decline. High-NA shipment guidance revised down. Memory recovery delayed into 2027 H2 or beyond. Any of these moves me from €820 to roughly €700.

**Toward more bullish:** Two consecutive quarters of order book up double digits sequentially. TSMC commits to faster A14 ramp with High-NA. Service revenue mix accelerates past 30% inside 18 months. US export controls relax (lower probability but not zero). Any of these moves me from €820 to roughly €900-950.

**Toward "no view":** A scenario where the cycle recovery is delayed but High-NA accelerates simultaneously — these contradict each other in the standard models but could occur because they have different drivers (memory cycle vs leading-edge logic capacity). I'd want to see two quarters of data before reweighting.

## A note on time horizon

ASML is one of those names where the right holding period is meaningfully longer than the right analytical horizon. I am writing this analysis on a 12-month horizon; my actual position thesis is closer to 5 years. The reason is that the cycle dominates the next 12 months and the structural shift dominates the next 5. If you are sizing a position based on the 12-month view, you should be cautious about volatility. If you are sizing based on the 5-year view, the current price probably looks attractive on most outcomes that aren't the deep bear.

I'd rather be clear about this than fudge it. The post is a 12-month decomposition because that's the horizon I can be most analytically precise about. The actual position decision integrates a longer horizon, where the dispersion of outcomes narrows considerably and the structural argument dominates.

I hold the position because the 5-year picture looks favorable in most paths and the moat is genuinely durable. I am not adding meaningfully at €685 because the 12-month picture is closer to fair than cheap. That nuance — comfortable holder, marginal buyer — is the honest summary of where I land.

---

*This is research, not personalized investment advice. I hold a position in ASML. Past performance does not guarantee future results.*

*Project Owner Mahapatra is the founder of [Dawo](https://dawo.ai), an AI research engine that runs this kind of analysis automatically across the stocks you own. He was previously Head of Marketplace at Uber Eats EMEA. Reach him at contact@example.com.*
