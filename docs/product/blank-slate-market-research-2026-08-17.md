# Blank-Slate Market Research & Product Strategy — 2026-08-17

> **Product direction update — 2026-10-01:** The initial product ICP is now the global professional with $100k-$5M invested. Amsterdam/NL technology professionals remain a high-signal acquisition and research cohort, not the boundary of the product. The universal portfolio, research, decision, and record system is global; tax and equity-compensation logic is added as jurisdiction-specific coverage.

**Question posed:** throw away the locked wedges and customer profiles; research from a blank slate and answer:
1. Is the Amsterdam tech-expat with a concentrated six-figure portfolio the right customer?
2. Why do they buy, and why do they stay?
3. What product designs solve their pain — and what are each design's failure modes?

**Method:** seven parallel web-research streams (2026-08-17): NL expat customer reality; NL/EU robo-advisors; equity-comp/RSU services; retail research subscriptions; AI-native copilots; EU portfolio trackers; NL human advice; plus regulatory/tax and business-model/retention evidence, and a post-mortem sweep. All findings sourced inline. Nothing below is inherited from prior Dawo strategy memos; where conclusions converge with (or diverge from) the locked wedge, that is stated explicitly in Part I §4.

---

# Part I — Synthesis

## 1. The load-bearing facts

1. **The advice vacuum is real, structural, and total.** Dutch investing is 67% execution-only; only ~5% of investors use an advisor ([AFM Consumentenmonitor Beleggers Q3-2024](https://www.afm.nl/~/profmedia/files/rapporten/2024/consumentenmonitor-beleggers-2024-q3.pdf), n≈4,600). The 2013/2014 provisieverbod priced human advice at €125–250/hr; private banking starts at €500k–1M (ABN MeesPierson doubled its floor to €1M in June 2025) and wants to sell your stocks into its own mandate; expat "wealth managers" have documented trust problems. "Second opinion" exists in NL only as a free lead-gen funnel into AUM management. **A €200–500k self-directed investor cannot buy non-conflicted, holding-level judgment at any price.**
2. **The RSU/concentrated-stock decision is unserved on the entire continent.** US players (Compound $5B AUM, Range, Candor, Cache) are structurally locked to the US tax code and SEC registration; EU tools (Ledgy, Carta) stop at company-side cap tables; stock-plan custodians (Schwab: 52 non-US jurisdictions) give custody and execution, never the decision. Every NL robo is a "wire us cash" machine that cannot even accept stock in kind.
3. **The felt pain is jurisdictional, not analytical.** Community evidence (r/DutchFIRE, Blind, expat forums): "the taxman takes half my vest," "I'm taxed on gains I never made" (box 3), "the rules keep changing under me," "there is no one I can ask." The community catechism — *sell at vest, buy VWRL at IBKR, mind the Jan-1 date* — is one sentence, yet re-asked endlessly; "$500k vested RSU, what now" threads show people don't follow it. What they crave is **confident, jurisdiction-aware confirmation for their specific situation**, not stock research.
4. **NL tax law just created a recurring computational product surface.** The 30%-ruling box 3 shelter (partiële buitenlandse belastingplicht) was abolished per 1 Jan 2025 — expat worldwide portfolios became wealth-taxable (grandfathered cohort until 1 Jan 2027). The tegenbewijsregeling means every NL investor should now compute actual-vs-deemed return annually (OWR form). The 2028 Wet werkelijk rendement (passed Tweede Kamer 2026-02-12, pending Eerste Kamer) would tax **unrealized** gains on listed stock annually at 36%. And crucially: **NL has no capital-gains lock-in** — selling appreciated RSUs is tax-free at personal level, so de-risking is blocked only by conviction and attention.
5. **The business-model evidence is sobering.** Proven EU consumer price band: €5–12/mo (Parqet ~€1M ARR, getquin 500k users). **No European company has demonstrated scale at €19–49/mo for pure software.** Causes of death in the graveyard: CAC-vs-bps economics, country-by-country fragmentation, retail→B2B pivots, marketing claims (never "bad analysis"). Finance is the lowest-churn consumer subscription vertical (~2–4%/mo) and **portfolio-connected activation is the single best-documented retention lever**. Generic AI chat demonstrably churns (Fiscal.ai killed its own copilot); grounded, portfolio-linked, verified output retains.
6. **The regulatory bright line is workable and precise.** Without an AFM license: uniform symbol-level research, objective portfolio facts, tax computation, and user-authored decisions are all legal. Any personalized transaction verb ("trim to 10%") is licensed investment advice under MiFID II — and ESMA says disclaimers cannot recharacterize it. An AFM advice license: €75k initial capital, up to ~€100k application cost, 6–12+ months, a compliance organization.

## 2. Q1 — Is this the right customer?

**Yes as a beachhead — but the research reframes both the persona and the job.**

- The Amsterdam tech expat is the *densest cluster* of a bigger customer, not the customer. ~110,000 30%-ruling holders (2022), ICT the #1 sector, average income €116k, concentrated in Amsterdam/Eindhoven — but the "six-figure-portfolio expat" is plausibly only 20–40k people in NL, and knowledge-migrant inflow fell 26% in 2024. Superb first-1,000-users pond (dense, English-speaking, clustered on Reddit/Blind, acute pain, zero incumbents); hopeless venture-scale TAM alone.
- The real customer: **the serious self-directed investor in NL with equity compensation or a concentrated book** — ~500–600k Dutch adults hold ≥€50k invested and are execution-only, and all of them were just handed the same box 3/OWR/2028 problems. The expat is the sharpest wedge into that population: pain arrives earlier (forced RSU concentration at first vest), harder (2025 tax shock), with the least local support.
- The stated job needs re-founding. "Reduce risk without reducing returns" is, in this jurisdiction, mostly a *behavioral and computational* problem — no tax penalty for selling, no exchange-fund engineering needed. The blocker is conviction, attention, and the absence of anyone credible to confirm the move. That is an analysis-and-decision product, buildable without a license.
- **Anti-persona caution:** a segment whose correct default fits in one sentence is dangerous for a subscription. The product must be built on what *recurs* — vests, the Jan-1 snapshot, the April OWR computation, the 2028 transition, and the rest of the portfolio — not on delivering the catechism once.

## 3. Q2 — Why they buy, why they stay

**Buy: at a forced-decision moment, from the only non-conflicted party in the market.** Trigger moments are enumerable and dated: an RSU vest (~50% tax shock + fresh concentration), the first worldwide box 3 bill (April, new since 2025), a big red day on employer stock, the Jan-1 snapshot, the 2028 transition. Their current options at that moment: free Reddit (generic), ChatGPT (13–66% already use it; ungrounded, no portfolio, no memory), a €200/hr mortgage-oriented planner, or a commission-shop expat advisor. The compelling purchase: *"Something that knows my actual portfolio, my actual tax situation, and the Dutch rules — computes what this moment costs me, shows me what my book really is (one leveraged USD/US-tech bet), gives me an analyst-grade read on what I hold, and lets me make and record my own call."* Positioned against the €1,000–2,250/yr human/AUM alternative, not against €5 trackers.

**Stay: because of structure, not content.** In order of documented strength:
1. **Portfolio connection** — the activated-cohort retention effect is the strongest lever in the literature.
2. **The calendar** — quarterly vests + Jan-1 + April filing + rule changes give built-in cadence; ordinary research subs churn on "insight windows."
3. **The compounding record** — decisions + reasons + revisit conditions + outcomes accumulate into something no fresh ChatGPT session can replicate. The only market analog (Simply Wall St "Narratives") treats theses as community content, not a personal decision ledger.
4. **Annual billing to full-price users** — intro-offer cohorts churn 40–60% at renewal.

They leave if the product is generic chat, a one-shot audit, or alert noise — all three are documented churn patterns.

## 4. Q3 — Product design options

### Option A — The NL Investor's Decision Calendar (jurisdiction-first)
Portfolio-connected product whose spine is the Dutch tax-and-vest calendar: vest-day briefings (box 1 math, resulting concentration), Jan-1 snapshot optimizer, annual OWR actual-vs-deemed computation, 2028 transition modeling, 30%-ruling cliff tracking. Research layer secondary.
- **Why:** aims at the loudest researched pain; zero competitors (Blue Umbrella files, doesn't decide; trackers ignore tax; robos ignore everything); tax computation sits safely outside MiFID; recurrence is built into law.
- **Failure modes:** does not travel — every country is a new tax engine (country-by-country economics is documented robo-killer #2) → caps at the ~600k-person Dutch market unless jurisdiction-pluggable from day one; seasonal usage (April/January) unless portfolio connection keeps it warm; Belastingdienst or tax-filing incumbents could commoditize the OWR calc; the existing US-equity analysis engine sits mostly idle.

### Option B — The Second-Opinion Desk (judgment-first)
Analyst-grade, uniform, evidence-cited reads on what the user holds — employer stock first — plus the concentration X-ray, with the user authoring and recording Hold/Trim/Exit decisions.
- **Why:** confirmed whitespace (non-conflicted holding-level judgment is unbuyable below private banking); the price umbrella supports €20–30/mo only for this depth; the Simply-Wall-St legal pattern (same analysis for every viewer, user decides) is proven; the engine exists.
- **Failure modes:** retail research WTP is the historically disappointing category (B2C→B2B pivots litter the graveyard); the honest second opinion is often one sentence → subscribe-read-cancel; the engine is US-centric while half the target book is UCITS/EUR; generic-chat framing is the documented churn trap.

### Option C — The Vest Companion (Candor-for-Europe, minus execution)
Event-driven product around the equity-comp lifecycle: connect the stock plan; every vest triggers a structured session — tax math, concentration readout, uniform research on the employer, hedging literacy (collar education — listed single-stock options escape PRIIPs), UCITS-mapping education for proceeds — ending in a user-authored, recorded decision with revisit triggers.
- **Why:** shape US-proven (Candor); EU confirmed empty; quarterly cadence by construction; NL's no-CGT regime means software-only suffices (no 10b5-1 engineering); opens a B2B2C employer channel later (Bippit/Northstar evidence).
- **Failure modes:** product quality hangs on one ticker per user; private-company employees excluded; stock-plan connectivity (Schwab/MS/Fidelity) has no clean EU API path — expect CSV/manual-import friction; standalone TAM is the 20–40k sharp persona unless it expands to the whole portfolio; employer-channel optics ("employer sponsors a tool that says sell employer stock").

### Option D — Tracker-plus-judgment (volume play) — REJECTED as lead
€5–12/mo getquin-style freemium tracker with an evaluative layer.
- **Why tempting:** the only EU-proven price band; the "descriptive-not-evaluative" gap is confirmed; RSU-aware tracking is open even inside the funded tracker category.
- **Failure modes (worst option):** head-on against funded incumbents (getquin/State Street €12M, Finary/PayPal Ventures €25M) adding AI meters now; broker-connectivity plumbing is their moat; LLM-depth analysis uneconomic at €7/mo; documented category ceiling ~€1–5M ARR. Keep only the free vesting-aware exposure X-ray as an acquisition surface.

### Option E — B2B2C employer benefit — a year-two channel, not a founding strategy
- **Why:** attacks CAC (the #1 documented killer); follows the "B2B survives" pattern; employer-paid equity education is a real budget line (Bippit from £3,000/yr; Northstar raised $24M for it).
- **Failure modes:** enterprise sales cycles at seed stage; low wellness-benefit uptake; conflict-of-interest optics; continental-EU market nascent (UK-first).

## 5. Recommendation — and the divergence from the locked wedge

**Build C as the entry, A as the retention spine, B as the differentiator and the reason the price is €25 and not €7.** One product: *the jurisdiction-aware second opinion for people whose money outgrew their attention* — vest-triggered on-ramp, Dutch decision-calendar cadence, analyst-depth uniform research underneath, every decision user-authored and recorded.

**Pricing per the evidence:** a €0–9 connected-portfolio tier (activation is the retention lever — don't paywall connection), premium ~€25/mo billed annually, positioned explicitly against the €1,000–2,250/yr human alternative. Never a personalized transaction verb; never the phrase "AI advisor" (that exact claim drew an SEC fine).

**Divergence from the locked wedge:** the research says **conviction capture is the moat but not the door**. For this customer, the door is the forced, dated, computable moments Dutch law creates — vest days and tax cliffs — where they currently stand alone. The conviction ledger is what makes them stay and what ChatGPT structurally cannot copy; leading with it would lead with the retention feature instead of the acquisition pain. The persona holds — as the wedge into "serious NL self-directed investors," not as the market.

**Standing anti-thesis (to be tested, not ignored):** no EU existence proof at €19+/mo; a one-sentence honest default; brokers bundling AI at €5; a Dutch-only spine that resists internationalization. Cheapest test of all four at once: **a concierge cohort of 15–20 Amsterdam tech workers through one real vest cycle, paid, before hardening any surface.**

**Open design problems with the most leverage:** (1) stock-plan connectivity for Option C (Schwab/MS/Fidelity data access in the EU); (2) jurisdiction-pluggable architecture for Option A's tax engine.

---

# Part II — Research findings (condensed, with sources)

## R1. Customer reality: tech-sector expats in NL

- **~110,000 30%-ruling users (2022); ICT #1 sector**; 97% degree-holders, 66% male, 54% ≤35, concentrated in Metropoolregio Amsterdam + Brainport Eindhoven; top nationalities India (15%), Turkey, Italy, UK ([SEO evaluation "Kunde, kosten en keuzes", 2024](https://www.seo.nl/wp-content/uploads/2024/06/2024-78-Kunde-kosten-en-keuzes.pdf)).
- **Mean income €116k** (full-year workers, 2022); 43% earn >€90k; 15.6% >€145k (same source, fig 3.8).
- Of the box-3-liable subset using partial non-resident status: 37% below the tax-free threshold, 18% <€100k wealth, **27% €100–500k, 7% >€500k** (same source, p. 6).
- **Inflow falling:** 16,000 non-EU highly-skilled migrants in 2024, −26% YoY, −39% vs 2022 ([CBS](https://www.cbs.nl/en-gb/news/2025/26/lower-immigration-in-2024-particularly-among-knowledge-migrants)). Ruling drops to **27% from 2027**; salary threshold raised; base capped at WNT norm ([PwC](https://www.pwc.nl/en/insights-and-publications/tax-news/pwc-special-budget-day/expat-ruling.html), [Baker Tilly](https://www.bakertilly.nl/en/inzichten/kennisartikel/expat-scheme-adjusted-not-30-not-30-20-10-but-a-27-ruling)).
- **RSUs standard tech comp** (€20–60k/yr on €64–140k bases per r/cscareerquestionsEU salary threads); RSU tax/sell questions recur constantly on r/DutchFIRE and Blind; sub-themes: ~50% tax shock at vest, ruling applicability, concentration, box 3 after keeping ([example Blind thread](https://www.teamblind.com/post/anyone-from-netherland-how-are-your-rsus-taxed-6y78wppx), ["best path forward for 500k vested rsu"](https://www.teamblind.com/post/best-path-forward-for-500k-vested-rsu-66gpdaxk)).
- **Advice usage near zero:** 20% of Dutch adults invest; 67% execution-only; ~5% advised; contrast 89% of mortgage-holders advised — advice in NL is a mortgage thing ([AFM Consumentenmonitor](https://www.afm.nl/~/profmedia/files/rapporten/2024/consumentenmonitor-beleggers-2024-q3.pdf)).
- **Brokers:** DEGIRO default (flatexDEGIRO 3M+ accounts), IBKR the "serious money / might-move-country" choice, Meesman for hands-off, Trade Republic for small tickets.
- **Expat advisors have a trust problem:** Blacktower Trustpilot 3/5, fake-endorsement scandal ([Trustpilot](https://www.trustpilot.com/review/blacktowerfm.com)); advisor-seeking posts on r/Amsterdam go unanswered.
- Representative pain quotes (translated where needed): "The taxman just takes 50% of every vest here" ([r/DutchFIRE](https://www.reddit.com/r/DutchFIRE/comments/13i994n/mooie_basis_opgebouwd_hoe_nu_verder/jk8uvbn/)); "Can you sell your RSUs? If yes, do it. Mega exposure to 1 company" ([r/DutchFIRE, score 19](https://www.reddit.com/r/DutchFIRE/comments/111fp7v/weinig_focus_nieuw_plan_maken/j8edz93/)); "You risk the stock dropping AND losing your job" ([r/DutchFIRE](https://www.reddit.com/r/DutchFIRE/comments/o3dfb1/i_read_all_beginner_thread_but_still_confused_a/h2eypt6/)); "paying €10k+ every single year in april for the belasting is bonkers" ([r/DutchFIRE](https://www.reddit.com/r/DutchFIRE/comments/1kgsg3u/blijf_jij_bij_fire_in_nl/mrvjbri/)); "€30k/yr to the wealth manager. I hope you get something back for that" ([r/DutchFIRE](https://www.reddit.com/r/DutchFIRE/comments/1jordhy/ben_al_fire_maar_onzeker_over_situatie/mku456w/)).
- **Segment's felt pain in five lines:** (1) forced, pre-taxed concentration at vest; (2) taxed on gains never made (box 3), newly personal since 2025; (3) rules keep changing — planning paralysis; (4) no one to ask — the real advisor is r/DutchFIRE + Blind, free, in English; (5) they crave the confident NL-correct default for *their* situation, not stock picks.
- **Trusted voices (verified):** r/DutchFIRE, r/eupersonalfinance, Blind, Jong Beleggen podcast (Pim Verlaan & Milou Brand), IamExpat/Expat Republic content ecosystems, tax boutiques' RSU explainers (Blue Umbrella, TaxSavers) which rank #1 for these queries.

## R2. NL/EU robo-advisors & managed investing

| Player | Fees | Traction | Concentrated stock? |
|---|---|---|---|
| Meesman (NL) | ~0.4–0.5% all-in | ~€3.5B AUM, >100k accounts | No — cash into own funds |
| Brand New Day (NL) | ~0.6–0.7% all-in | Major pension challenger | No |
| InDelta (NL) | ~0.57% (legacy) | Gone — absorbed by Wijs & van Oostveen 2023 | n/a |
| Scalable Capital (DE) | Wealth ~0.75%+TER | >1M clients, >€30B platform | Wealth not offered in NL; cash-only |
| Trade Republic (DE) | €1/trade; no managed product | 8M+ customers, >€100B; 2026 Dutch-IBAN push | No |
| ING Eenvoudig Beleggen | ~1% all-in | — | Managed side cash-only |
| ABN Begeleid Beleggen | ~1.2–1.4% all-in | Bought BUX €68M 2024 | Advice only at MeesPierson ≥€1M |
| Indexa Capital (ES) | ~0.41% all-in | >138k clients, >€4.6B | No NL presence |
| Semmie (NL) | 0.85% + €3.99/mo | >€1.6B, >30k customers | No |
| Peaks (NL) | €1.99–4.99/mo + 0.25–0.5% | Alive post-Rabobank exit | No |
| Revolut Robo | 0.75%/yr | EEA incl. NL, English UI | No |

Key sources: [Meesman FAQ](https://www.meesman.nl/veelgestelde-vragen/), [Scalable factsheet](https://de.scalable.capital/assets/kcbf79ije7q7/1EpgZas9uaqzLVamGIPTVR/f52feeec154c203bb47c82361ba67d03/202605_Scalable_Capital_Factsheets_DE_en.pdf), [Trade Republic NL launch](https://www.dutchnews.nl/businesswire/trade-republic-launches-its-dutch-banking-offering-challenging-local-banks-with-a-free-current-account-with-a-dutch-iban-and-2-interest-uncapped-on-all-cash-deposits/), [ABN-BUX](https://www.abnamro.com/en/news/abn-amro-completes-acquisition-of-bux-bux-becomes-a-subsidiary), [in-kind transfer comparison](https://www.beleggingsrekeningen.nl/blog/portefeuille-overboeken-acht-brokers-en-banken-vergeleken/).

**Verdict:** every player is an "exit your stocks, wire us cash" machine; none accepts in-kind stock into a managed product or advises on employer stock; nobody markets to RSU-holding expats. Fee anchor: 0.75% on €300k = €2,250/yr. Category consolidation is real (InDelta, BUX, Index Capital→Semmie, Rabobank/Peaks exit, Scalable NL pullback).

## R3. Equity-comp / RSU services

- **US wealth/RSU RIAs — US-only, US-tax-shaped:** Compound Planning $5B AUM Apr 2026, 75% YoY ([BusinessWire](https://www.businesswire.com/news/home/20260408208377/en/Compound-Planning-Surpasses-$5-Billion-in-AUM-to-Mark-75-Growth-Adds-Four-Senior-Hires)); Range flat-fee $3,950–12,500/yr, ~$3B advised ([pricing](https://www.range.com/pricing)); Harness → tax-first advisory $250/session ([harness.co](https://www.harness.co/services/)); **Candor** — the closest analog: SEC-RIA automating RSU selling, 15-min 10b5-1 setup, auto-diversification ([candor.co/for-employees](https://candor.co/for-employees)) — US persons only; Secfi — Amsterdam-founded but serves US option-holders; pivoted financing→wealth RIA when the IPO window shut ([secfi.com](https://secfi.com/)); Equitybee — options-exercise funding, US+Israel.
- **Stock-plan administrators — custody without advice:** Schwab full brokerage in **52 non-US jurisdictions** ([press release](https://pressroom.aboutschwab.com/press-releases/press-release/2023/Schwab-Stock-Plan-Services-Expands-International-Capabilities-Offers-Fully-Featured-Accounts-to-18-Additional-Countries/default.aspx)) but no international advisory tier and [PRIIPs blocks US funds](https://international.schwab.com/PRIIPS-Regulation); Morgan Stanley at Work's concentrated-position toolkit (10b5-1, collars, exchange funds) is a US wealth-management funnel; Fidelity gives non-US participants education + custody only.
- **Concentrated-stock products — structurally US-locked:** Cache exchange funds $100k min, 0.40–0.95% ([usecache.com](https://usecache.com/legal/fee-schedule)) solve US §721 deferral — moot in NL, accredited-only, PRIIPs-blocked; Frec/Wealthfront direct-indexing require US residency. **Loophole:** listed single-stock options (collars) are EU-retail-accessible — nobody packages this.
- **EU-native tools — company-side only:** Ledgy (cap tables, vesting dashboards, trade facilitation — zero decision support); Capdesk folded into Carta 2022; Blue Umbrella tax filing €149–199, explicitly no strategy.
- **Verdict:** the gap is structural, not incidental. US moats *are* the US tax code + RIA registration; EU players stop at the cap table because advice triggers MiFID II. The Amsterdam RSU holder gets custody (Schwab), admin (Ledgy), filing (Blue Umbrella) — **nobody owns the decision**. And the NL decision is *simpler* (no CGT): what's missing is conviction/judgment support, not financial engineering.

## R4. Retail research subscriptions

- **Price band $10–55/mo is crowded and stable:** Simply Wall St $10–21.50 (claims 7M investors; "Narratives" = user-authored theses as community content); Koyfin $39–79 (pivoting to advisors); Seeking Alpha Premium $299/yr (~250k members claimed; raised $239→$299 over three years without visible collapse — the strongest WTP datapoint; [Virtual Analyst Reports](https://www.prnewswire.com/news-releases/seeking-alpha-launches-virtual-analyst-reports-its-first-ai-powered-tool-for-smarter-investment-research-302327635.html)); Morningstar Investor $249/yr (managed retail decline — free tier killed 2022, Office shut 2026, AI redirected B2B); TIKR $25–55; Zacks $249/yr (three data breaches, ~12M accounts); Motley Fool $99→$13,999 upsell ladder (~500k+ Stock Advisor members); Fiscal.ai $39–79 (350k+ registered, $10M Series A, explicitly strong EU coverage).
- **The category's own AI lesson:** generic chatbots churn — **Fiscal.ai retired its co-pilot for high churn**; what retains is LLM synthesis on proprietary corpora and verified data ([Investment Talk](https://www.investmenttalk.co/p/llm-workflows-in-the-financial-space)).
- **Structural weak points:** Morningstar retreating from retail; Zacks reputationally damaged; Motley Fool monetizes churn; only Simply Wall St does user-authored conviction, and not as a personal record.

## R5. AI-native copilots (2024–2026)

- **PortfolioPilot** (Global Predictions): $29/$99/$149 mo tiers; 50k+ users, $40B+ connected assets (not AUM), only $4M raised; SEC internet-RIA; survived a **$175k AI-washing fine (Mar 2024)** ([SEC 2024-36](https://www.sec.gov/newsroom/press-releases/2024-36)); **no EU offering**. Proof prosumers pay $29–99/mo when the product reads *their* portfolio.
- **Magnifi** (TIFIN): ~$11–14/mo + 0.23% managed; 45k+ subscribers; full RIA+brokerage; US-only.
- **Deaths/pivots:** Delphia — $225k AI-washing fine, retail shut; Parthean — consumer coach → B2B paraplanning; Toggle → Reflexivity (institutional, $30M Series B); Fey ($25/mo) → acquired by Wealthsimple 2025.
- **Broker bundling (commoditization):** Robinhood Cortex in Gold $5/mo; Public Alpha free; **eToro** (MiFID-licensed, EU-scale) shipped Tori AI + Alpha Portfolios + "AI-first" app.
- **Raw LLMs are the biggest competitor by usage:** 13% of 11,000 surveyed retail investors already use ChatGPT/Gemini for stock selection; 54% used chatbots for research ([Finimize/eToro survey](https://finimize.com/content/ai-chatbots-are-shaking-up-how-retail-investors-pick-stocks)); ~two-thirds of US retail use AI to inform decisions ([Investing.com](https://www.investing.com/news/stock-market-news/survey-nearly-twothirds-of-retail-investors-use-ai-to-inform-market-decisions-4598846)).
- **Survivor patterns:** fully regulated stack (RIA as moat) OR strict disclaimer-only research; the vague middle died. In the EU, ESMA's May 2024 statement keeps AI advice under MiFID II suitability ([ESMA](https://www.esma.europa.eu/press-news/esma-news/esma-provides-guidance-firms-using-artificial-intelligence-investment-services)); **no pure-AI startup has crossed the MiFID advice moat at consumer scale**. Nobody in the field does capture/revisit/calibration of user beliefs.

## R6. EU portfolio trackers

- **getquin** (Berlin): free / €89.99 / €149.99 yr; **500k+ users, €20B+ tracked; €12M (May 2026, State Street IM + Portage)**; best NL connectivity (DEGIRO, Trade Republic, IBKR, ING); AI agent flags diversification/concentration — with heavy disclaimers.
- **Parqet** (Hamburg): ~€99.99–329.99/yr; **350k+ users, bootstrapped ~€1M ARR**; German tax dashboard; shipped an MCP server exposing portfolios to external AI.
- **Portfolio Performance:** free open-source; anchors DACH/NL price expectation at €0.
- **Sharesight** €7–23/mo; **Snowball** $79.99–249.99/yr (quant tools, no AI); **Delta** (eToro) — "10 AI uses/mo" as paywall meter; **Finary** (Paris) — €54.99–349.99/yr, 1M+ claimed users, **€25M Series B Sept 2025 (PayPal Ventures)** for "AI wealth tools."
- **Verdict:** validated €7–13/mo band; premium sells analysis-not-accounting; all trackers are *descriptive*, none *evaluative*; **RSU/vesting/concentration features absent across the entire category** — an open niche even among the funded incumbents.

## R7. Human advice in NL

- Fee-only planners €100–250/hr; comprehensive plan €500–2,500; subscriptions €1,500–2,000/yr ([Trustoo](https://trustoo.nl/kosten/financieel-adviseur-kosten/), [FFP](https://ffp.nl/wat-is-financial-planning/kosten-financieel-planner/)); ~3,000 CFPs; oriented to mortgages/pensions/estate; **no mainstream planner markets RSU/concentrated-stock expertise** — the best resource is an unaffiliated content site ([VestingStrategy NL guide](https://www.vestingstrategy.com/guides/netherlands-30-percent-ruling-equity-compensation)).
- Expat advisors (Beacon, Blacktower, Black Swan, EAFA) sell cross-border plumbing (FATCA, PFIC, pensions), not stock-level judgment.
- **Private banking thresholds:** ABN MeesPierson €1M (raised June 2025, [Investment Officer](https://www.investmentofficer.nl/nl/nieuws/abn-amro-verhoogt-instapdrempel-voor-private-banking-naar-1-miljoen)); ING/Van Lanschot/Rabobank €500k; ~0.95–1.4%/yr; discretionary mandates that would liquidate the employer stock.
- **"Second opinion" is universally a free one-shot lead-gen funnel** into AUM management ([Heeren](https://heerenvb.nl/second-opinion/), [Evolf](https://www.evolf.nl/secondopinion), US branch equivalents). Nobody productizes a standing, holding-level, non-conflicted second opinion.
- Root cause: the 2013/2014 **provisieverbod** ([AFM](https://www.afm.nl/nl-nl/sector/adviseurs-bemiddelaars-en-gevolmachtigde-agenten/beloning/provisieverbod)) → explicit-fee advice → banks retreated to execution-only → advice gap at exactly €200–500k.

## R8. Regulatory & tax frame

### MiFID II / AFM bright lines (unlicensed software)
**MAY:** show the user's own portfolio facts (weights, concentration, exposure, VaR, overlap); flag facts against disclosed objective rules ("NVDA is 40%; >25% is commonly considered concentrated"); publish **uniform** symbol-level analysis (same for every viewer, methodology disclosed) — qualifies as research/information; provide education; **compute tax consequences**; let the user author and record their own decision.
**MAY NOT:** recommend a transaction in a specific instrument tailored to the person ("trim to 10%", "sell 120 shares", "replace VTI with VWCE for you"); do so implicitly (personalized "for you" rankings, suitability-flavored language, suggestion adjacent to an execution deep-link); rely on disclaimers (ESMA: substance over form — [Supervisory Briefing ESMA35-43-3861](https://www.esma.europa.eu/sites/default/files/2023-07/ESMA35-43-3861_Supervisory_briefing_on_understanding_the_definition_of_advice_under_MiFID_II.pdf)); hide behind "it's AI output" (firm fully responsible); take payment for steering users into instruments (the AFM finfluencer-fine fact pattern: €544k + €256k fines Sept 2024, [AFM](https://www.afm.nl/en/sector/actueel/2024/september/boete-finfluencer-samenwerken-Venne)).
**Gray zone:** portfolio-aware *sequencing* of generic research ("because you hold 40% NVDA, here is the NVDA card") is defensible when the card is generic; get NL counsel before marketing.
**License cost if ever needed:** €75k initial capital (advice-only, no client assets), AFM application up to ~€100k, 26-week statutory decision, realistically 6–12+ months + compliance organization ([Charco & Dique](https://charcoendique.nl/nieuws/ifr-ifd-nieuw-prudentieel-regime-beleggingsondernemingen/), [AFM](https://www.afm.nl/nl-nl/sector/beleggingsondernemingen/vereisten-en-vergunningen/eenmalige-kosten)).

### Precedents
Simply Wall St (uniform-analysis pattern, "no buy/sell recommendations"); getquin (disclaimer drafted explicitly against the Wft); PortfolioPilot (the counter-example: registered as an SEC RIA to give personalized recommendations — no EU equivalent registration). AFM enforcement so far targets illegal intermediation/promotion for commission, not neutral analytics.

### NL tax-created decision moments (the product's natural calendar)
1. **RSU vest** — box 1 income at vest (top 49.5%); shares become box 3 assets; sell-vs-hold decision; concentration begins here.
2. **Jan-1 box 3 snapshot** — wealth measured once/yr; December is the annual restructuring moment (2026: 6.00% deemed return on investments, 36% rate, €59,357/partner exemption in 2027).
3. **Annual tegenbewijs (OWR) computation, 2017–2027** — post-HR-6-juni-2024, every investor should compute actual return (incl. unrealized, no cost deduction) and file when it beats the forfait ([PwC](https://www.pwc.nl/nl/actueel-en-publicaties/belastingnieuws/inkomen/Box-3-tegenbewijsregeling-analyse-arrest-en-vervolgproces.html)). Recurring, computational, unserved.
4. **30%-ruling cliffs** — partial non-resident status abolished 1 Jan 2025 (worldwide box 3 liability; grandfathered cohort until 1 Jan 2027) ([Business.gov.nl](https://business.gov.nl/staff/employing-staff/the-expat-scheme-30-percent-ruling-in-the-netherlands/)); each ruling's own 5-year expiry is a second personal cliff.
5. **2028 Wet werkelijk rendement** — passed Tweede Kamer 2026-02-12, pending Eerste Kamer (amendments expected Aug 2026); main rule = accrual tax: 36% annually on realized AND unrealized gains of listed stock ([EY](https://www.ey.com/nl_nl/technical/tax/tax-updates/wet-werkelijk-rendement-box-3)). Creates a 2026–27 restructuring window, an annual tax-cash-flow-on-paper-gains problem (natural forced-trim moments), and loss-harvesting logic. **Track the Eerste Kamer.**
6. **PRIIPs boundary** — EU retail cannot buy US-domiciled ETFs (no KID); legacy positions can be held/sold, not added to; workarounds: options assignment, elective professional status (2-of-3: >€500k portfolio, ~10 trades/quarter, 1yr professional experience).

## R9. Business-model & retention evidence

- **Proven EU price band €5–12/mo** (Parqet ~€1M ARR; getquin; Scalable PRIME+ €4.99 with 600k+ platform clients; eToro Club $4.99–14.99). **No EU existence proof at €19–49/mo for standalone software.** US anchors at that band: Seeking Alpha, Koyfin, TradingView (~$173M rev 2023), PortfolioPilot.
- **Churn:** consumer finance = lowest-churn vertical (~2–4%/mo); research subs churn on macro mood and "insight windows"; intro-offer cohorts churn 40–60% at renewal vs 15–25% full-price ([MarketWise 10-K FY2024](https://www.sec.gov/Archives/edgar/data/1805651/000162828025010781/mktw-20241231.htm): 737k→506k paid subscribers in one year; recovery came from moving upmarket). **Portfolio-connected activation is the single best-documented retention lever** ([Propel benchmarks](https://www.trypropel.ai/resources/blogs/retention-benchmarks-by-vertical-2026)).
- **AUM alternative is economically broken at consumer scale:** Nutmeg — never profitable in 13 years, >£80M cumulative losses, sold to JPM as a distribution buy; Vanguard Invest Germany closed 2023; JPM/UBS/US Bank robos shut 2023–24. Survivor (Scalable) pivoted robo→brokerage+subscription.
- **NL market sizing:** ~2.2M of 8.4M households hold investments; record €204.3B household securities (end-2025, [DNB](https://www.dnb.nl/en/general-news/statistical-news/2025/households-with-investments-close-2024-with-record-securities-holdings/)); Dutch households invest only 23% of freely disposable assets vs 36% EU average (structurally under-invested, growing); **~500–600k serious-DIY prospects (≥€50k invested, execution-only)**.
- **B2B2C:** employer financial wellness exists (Bippit UK from £3,000/yr; Northstar raised $24M; Origin ~$2.39 ROI claim); continental-EU market nascent; equity education is a component, not yet a standalone EU budget line.
- **Verdict:** €19–49/mo is defensible only if (a) portfolio-connected, (b) positioned against €1,000–2,250/yr advice/AUM alternatives, (c) sold annually to full-price activated users — with a €5–12 entry tier as the EU-proven on-ramp.

## R10. Post-mortems — recurring causes of death

1. **CAC vs. bps** — B2C robo fee models can't buy customers (Nutmeg >£80M; Moneyfarm Germany exit after 1 year; ETFmatic→Aion→Finax "loss-making"; Peaks: Rabobank ~€27M write-off). Distribution owners end up owning survivors.
2. **Country-by-country economics** — passporting is legal, not economic; CAC, tax wrappers, and trust are re-paid per country.
3. **B2C→B2B gravity** — retail WTP for research/analysis is thin; the graveyard is pivots, not corpses (Sentieo→AlphaSense, Atom→Toggle, Toggle→Reflexivity, Tornado→Public, Parthean→B2B, Secfi→RIA, Titan→"wealth management for tech employees").
4. **Marketing claims are the regulatory kill-zone, not bad advice** — Delphia $225k (claimed AI it never ran, retail shut), Global Predictions $175k, Titan $1.04M (hypothetical performance). "User authors the decision, we keep the record" is precisely the posture that avoids this class of death.
5. **Complexity doesn't survive retail** — Scalable's VaR strategy needed "roadshows and a sales team" and underperformed anyway ([FinanceFWD](https://financefwd.com/de/scalable-capital-value-at-risk/)); simple, legible products survived.

---

# Appendix — Whitespace summary & next steps

**Confirmed whitespace (no credible product for an EU-resident tech professional with concentrated equity):**
1. The concentrated-position *decision* ("what should I believe about my employer stock, how fast to sell down") — zero products on either continent.
2. A standing, holding-level, non-conflicted second opinion (everything so named is a one-shot AUM funnel).
3. Hedging literacy for EU retail (collars on single stocks are PRIIPs-exempt; nobody packages it).
4. RSU-aware tracking (vesting schedules, employer-concentration alerts, sell-down what-ifs) — open even inside the funded tracker category.
5. A regulated (or regulation-respecting) AI copilot for EU retail — the MiFID advice moat is uncrossed at consumer scale.

**Immediate next steps proposed:**
1. Concierge cohort: 15–20 Amsterdam tech workers through one full vest cycle, paid, before hardening surfaces. Kill/continue evidence on: WTP above €12/mo, the one-sentence-default risk, and which of C/A/B they actually pull for.
2. Design spikes on the two open problems: stock-plan data access (Schwab/MS/Fidelity in the EU) and a jurisdiction-pluggable tax engine.
3. NL counsel review of capture-flow and marketing language against the ESMA advice-definition briefing before any public marketing to this segment.
4. Track the Eerste Kamer on Wet werkelijk rendement (amendments expected from the Aug 2026 cabinet decision) — the 2028 regime shapes Option A's biggest feature.
