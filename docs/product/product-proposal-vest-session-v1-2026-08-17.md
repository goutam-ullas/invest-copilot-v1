# Product Proposal v1 — Dawo for the Equity-Comp Investor ("Vest Session")

**Date:** 2026-08-17
**Status:** Phase 0 validation plan; Phase 1 build not approved. Amended by
Section 12 after independent product review and HF V15 diagnosis. Successor to
[blank-slate-market-research-2026-08-17.md](blank-slate-market-research-2026-08-17.md).
**One-line:** The jurisdiction-aware, verifiable second opinion for investors whose money outgrew their attention — triggered by the equity-comp lifecycle, powered by uniform research, ending every time in a decision the user authors and Dawo records.

---

## 1. Product definition (one paragraph)

The user connects their brokerage accounts and imports their stock plan. On onboarding and at **every vest**, Dawo runs a **structured session**: the Dutch tax math of the moment, an objective concentration and portfolio-health readout, uniform analyst-grade research on the employer and every held name, category-level education on where proceeds could go, and drift against the user's *own* target allocation — ending in a **user-authored, recorded decision** (with a required "because →" and an optional revisit condition) that Dawo seals, monitors, and reopens when the facts change. Between vests, the **NL decision calendar** (Jan-1 snapshot, April OWR computation, rule changes, fired triggers) keeps the product warm. Dawo never recommends a transaction, never defaults a fund, never takes placement money — the user decides; Dawo supplies evidence, computes the consequences, and keeps the proof.

**What this is not (binding scope discipline):** not trade execution; not a robo/managed product; not personalized advice; not a tracker competing at €5/mo; not a picks product; not the full fund-research firehose surfaced to retail.

## 2. Customer and positioning

- **Beachhead:** the serious self-directed investor in NL with equity compensation or a concentrated book (~500–600k adults with ≥€50k invested, 67% execution-only, ~5% advised). **Wedge within it:** the Amsterdam/Eindhoven tech expat (~110k 30%-ruling holders, ICT #1 sector, mean income €116k) — densest pain, earliest trigger (first vest), least local support, reachable via r/DutchFIRE, Blind, expat channels.
- **Positioning:** against the **€1,000–2,250/yr** alternatives (fee-only planner hours, 1%/yr gatekept private banking that would liquidate the position into its own mandate) — never against €5 trackers. The claim: *"the second opinion you can't otherwise buy below €1M — data-backed, verifiable, and it's your decision."*
- **Why now:** partial non-resident status abolished 1 Jan 2025 (expat worldwide assets now box 3-taxable; grandfathered cohort ends 1 Jan 2027); annual OWR actual-return computation now pays for many investors; Wet werkelijk rendement (2028, pending Eerste Kamer) will tax unrealized gains annually — a dated restructuring window and a permanent forced-decision cadence.
- **Language rule:** never "AI advisor," never performance promises, never transaction verbs. The marketing surface sells *process verifiability* ("sealed on date X — verify it yourself"), the researched trust gap vs raw ChatGPT.

## 3. Compliance architecture (product constitution)

These are product rules, not legal footnotes. Every surface is reviewed against them; ESMA is explicit that disclaimers cannot recharacterize substance.

| # | Rule | Rationale |
|---|---|---|
| C1 | **Research cards are uniform**: identical content for every viewer; the user's portfolio only *selects* which cards appear, never alters them. Methodology page linked from every card. | Keeps output "investment research/information," outside the MiFID II personal-recommendation perimeter (ESMA35-43-3861). |
| C2 | **No personalized transaction verbs, ever** — no "trim/sell/buy/rebalance/replace" aimed at the person, no personalized rankings "for you," no suggestion adjacent to an execution deep-link. | The personal-recommendation trigger. Substance over form. |
| C3 | **Rebalancing = user target + objective drift.** The user sets a target allocation (or picks a disclosed generic template, clearly labeled as generic). Dawo computes and displays drift. Dawo never proposes the target and never says "rebalance now." | "Rebalance if needed" as a Dawo output is the licensed activity verbatim; drift-vs-your-own-target is arithmetic. |
| C4 | **Proceeds education is category-level only**: what a world-equity UCITS is; a uniform, objective comparison table (TER, domicile, replication, dividend leak) of a *category*. No default fund, no preselection, no "for you." | Specific-instrument mapping to the person = advice; and any paid placement = the AFM finfluencer fine pattern. |
| C5 | **Zero placement economics.** No referral fees, no broker/issuer payments, ever, on any screen where instruments appear. | AFM's actual enforcement pattern (€544k/€256k fines) is paid steering. |
| C6 | **Tax output is computation, presented as tax information** — "if you sell X, your box 1/box 3 picture changes as follows." Never framed as the reason to transact a specific instrument. | Tax computation sits outside the advice perimeter; blending it into a transact-nudge starts to cross. |
| C7 | **Fund-program content surfaces under MAR discipline**: producer identity, date/time, methodology, conflicts, and the trailing-12-month recommendation history on every disseminated directional view. The sealed verdict ledger IS this disclosure — surface it as such. | MAR Art. 20 + Del. Reg. 2016/958 govern public investment recommendations; compliance is disclosure, not licensing. |
| C8 | **No performance marketing.** Paper/backtest figures always labeled hypothetical with methodology; the sales asset is *verifiability of process*, never returns. | Every enforcement death in the research was a claims death (Delphia, Titan, Global Predictions). |
| C9 | **Decisions are authored by the user**: capture requires the user's own selection + free-text "because →". Dawo's UI language: "your decision, recorded" — never "Dawo's recommendation, accepted." | Both the compliance posture and the product truth. |
| C10 | **Revisit alerts state facts, not actions**: "The condition you set — operating margin < 20% — fired." Never "consider selling." | Keeps the retention loop on the legal side of C2. |

**Counsel checkpoint (before public launch, not before concierge):** one NL-counsel session covering (a) the session flow against the ESMA advice-definition briefing, (b) the MAR disclosure template for fund-derived cards, (c) marketing copy review. Budget: days, not months.

## 4. Core objects (domain model)

| Object | Definition | Exists today? |
|---|---|---|
| **Connected Book** | Brokerage holdings (SnapTrade/CSV) + imported Stock Plan, EUR base-currency view | Brokerage: ✅ SnapTrade + CSV. Stock plan: ❌ new. EUR lens: ❌ new |
| **Stock Plan** | Grants, vesting schedule, vested-unsold lot inventory, plan custodian | ❌ new (CSV/statement import + manual schedule entry, v1) |
| **Vest Event** | A dated vest: units, FMV, withholding estimate, resulting position delta | ❌ new (derived from Stock Plan; email/manual confirm in v1) |
| **Session** | The structured flow (§5) run at onboarding, each vest, and on calendar moments | ❌ new orchestration over ✅ existing engine outputs |
| **Research Card** | Uniform, methodology-linked analysis artifact: equity verdict card (Lead Analyst), ETF card (new), macro/theme context card | Equity: ✅ (Lead Analyst v2, sealed). ETF: ❌ new. Context: ✅ partial (theme surface, macro desk ship-dark) |
| **Decision Record** | User-authored Hold/Trim/Exit/Hedge + "because →" + optional revisit condition; sealed write-once | ✅ partial (examined_conviction capture design + verdict-seal infra); extend to vest context |
| **Revisit Trigger** | User-authored condition monitored by the event engine; firing reopens a Session | ✅ partial (event-driven reanalysis + notification bell); needs user-authored conditions |
| **Decision Calendar** | NL tax + plan dates: vests, Jan-1 snapshot, OWR filing window, ruling cliffs, 2028 transition | ❌ new |
| **Tax Snapshot** | Box 1 vest math; box 3 forfait vs actual-return (OWR) computation; ruling status; 2028 scenario | ❌ new (the "NL tax engine", built jurisdiction-pluggable) |
| **Target & Drift** | User-set target allocation; objective drift computation (C3) | ❌ new (simple) |
| **Ledger** | Public/sealed history of all Dawo research verdicts (MAR 12-month history) + the user's private decision history | ✅ (verdict seals write-once; Track-Along ledger wall + in-browser seal verify) — needs product surfacing |

## 5. The Session (core flow spec)

Triggered at onboarding, at every vest, when a revisit trigger fires, and at calendar moments. Target duration: 15–25 minutes. Every step ends with "continue," and the session is resumable.

1. **The moment, quantified (Tax Snapshot).** "This vest: N units at FMV €X = €Y box 1 income; estimated withholding €Z at your marginal rate; these shares are now box 3 assets — projected effect on your Jan-1 snapshot: €W." Onboarding variant: full-book box 3 picture + OWR check ("your 2025 actual return vs the 6.04% forfait — filing the OWR would save ≈€…" — computation, C6).
2. **What your book actually is (Health Readout).** Objective, rule-based: employer stock % of book (and % including unvested), sector/factor pileup, currency exposure, overlap between ETFs and picks, drawdown/VaR framing. Disclosed thresholds ("positions >25% are commonly considered concentrated"), never "too much *for you*."
3. **What we know about what you hold (Research Cards).** Employer stock first: full Lead Analyst card (verdict, variant perception, risk/reward, scenarios, sources) — sealed, dated, with the 12-month verdict history visible (C7). Then held picks; ETF cards (look-through, fee drag, overlap) when built. Cards are uniform; the session only *sequences* them.
4. **Your options, educated (not recommended).** The honest menu at a vest: sell / hold / hedge — each explained generically. Hedging literacy: what a collar is, that listed single-stock options are EU-retail-accessible, generic cost mechanics. Proceeds education: category-level UCITS table (C4). Drift view against the user's own target if one is set (C3).
5. **Your decision, recorded (Capture).** User selects Hold / Trim / Exit / Hedge / Defer + required "because →" + optional revisit condition (from a menu of monitorable conditions + free-form). Sealed write-once. A reasoned, documented *hold* — or a same-day full sale — are both success states; the product's win condition is a decision made and owned, not a particular action.
6. **What happens next (Standing state).** Confirmation of what Dawo now monitors (triggers, next vest, next calendar moment); the user's decision history/calibration view over time.

**Between-session surface** is deliberately quiet: the Calendar, the Ledger, fired-trigger notifications (≤2/wk cap stays), and the ambient portfolio-health view. No feed, no ideas stream for this product line.

## 6. Fund-research surfacing (triage — what's in, what's out)

**In (surfaced, MAR-disclosed):**
- Per-symbol sealed verdicts + full research cards (employer + held names) — the core.
- Factor/concentration lens on the user's book (objective computation using the factor engines).
- Macro-state context cards (regime/state readouts as context, not calls-to-action).
- The verifiability layer itself: seal-verify UX, 12-month verdict history, methodology pages (Track-Along Phase 1 components repurposed).

**Out (not surfaced to this product; revisit only with counsel + evidence of pull):**
- Pod books, optimizer allocations, book weights (model-portfolio territory: heaviest MAR surface, "complexity doesn't survive retail," irrelevant to a buy-and-hold UCITS holder).
- Short-side/derivative strategy research.
- Any paper-track *performance* framing (C8) — the fund line remains a sealed internal program; only its process integrity is a consumer-facing asset.

## 7. Tiers and pricing

| | **Connected (free)** | **Pro (~€25/mo, billed annually ~€240/yr; monthly €29)** |
|---|---|---|
| Connect brokerage + import stock plan | ✅ | ✅ |
| Exposure X-ray incl. vesting-aware concentration | ✅ | ✅ |
| Decision Calendar (dates + reminders) | ✅ | ✅ |
| Sessions | 1 full session (onboarding) then previews | Unlimited (every vest, trigger, calendar moment) |
| Research cards | Employer card preview (blurred deep sections — show-don't-hide) | Full depth, all holdings |
| Tax Snapshot | Vest math only | Full: box 3, OWR computation, 2028 scenarios |
| Decision Records + revisit triggers | 1 active | Unlimited |
| Target & Drift | — | ✅ |

Rationale from the evidence: portfolio connection is never paywalled (activation is the retention lever); free tier proves the "aha" (X-ray + one real session); Pro is priced against the €1,000–2,250/yr human alternative and sold annually to full-price users (intro-discount cohorts churn 40–60% at renewal — avoid intro pricing; use a 14-day trial instead). Existing €19 Pro remains for the legacy surface; this line launches at €25 — revisit unification later.

## 8. Build plan

### Phase 0 — Concierge (weeks 0–6). Gate before any new code beyond scripts.
- Recruit 15–20 Amsterdam/Eindhoven tech workers with equity comp (r/DutchFIRE, Blind, warm network). Charge from day one (e.g., €15–25/mo or €99 for the cycle) — WTP is a primary measurement, free pilots measure nothing.
- Run Sessions manually: existing Lead Analyst cards + spreadsheet tax math + a human-assembled health readout; capture decisions in the existing capture flow where possible.
- Instrument everything: session completion, decision capture rate, "because →" quality, trigger opt-in, what users pull for next, willingness to pay at renewal framing.
- **Gates:** ≥50% complete a full session; ≥30% record a decision with a revisit condition; ≥8 of 15 say they'd pay ≥€15/mo unprompted-price-tested. **Kill/pivot criterion:** if users take the session once and show no pull for the record/triggers/calendar (pure one-shot audit behavior), do not build Phase 1 — revisit the weekly-companion model or the B2B channel.

### Phase 1 — MVP (weeks 6–16), only if Phase 0 gates pass.
| Epic | Contents | Size | Reuses |
|---|---|---|---|
| E1 Stock Plan import | CSV/statement parsers (Schwab, MSSB, Fidelity exports), manual grant/schedule entry, vest-event derivation + confirmation UX | M | CsvUploadModal patterns |
| E2 NL Tax Engine v1 | Box 1 vest math (incl. ruling status), box 3 forfait computation, Jan-1 projection. **Architecture rule: jurisdiction-pluggable from day one** (rules as versioned config per country-year, not inline code) | M | — |
| E3 Session orchestration | The 6-step flow (§5) as a resumable surface; sequencing of existing cards; session state | M | SlideOver/screen patterns, Brief |
| E4 Health Readout | Vesting-aware concentration, factor/currency/overlap readout with disclosed thresholds; EUR base-currency lens | M | risk analytics, factor engines |
| E5 Decision Records + triggers | Extend capture to vest context (Hold/Trim/Exit/Hedge/Defer), user-authored trigger conditions wired to the event engine, C10-compliant notifications | M | examined_conviction, verdict seals, event monitor, bell |
| E6 Decision Calendar | Vest dates + Jan-1 + OWR window + ruling cliffs; reminders | S | scheduler, notifications |
| E7 Compliance surfaces | Methodology pages, MAR disclosure block + 12-month verdict history on cards, seal-verify surfacing | S | Track-Along Phase 1, ledger wall |
| E8 Onboarding + billing | Equity-comp onboarding path ending in one completed Session; €25 annual Pro tier | S | onboarding, Stripe |

Explicitly **deferred from Phase 1**: OWR full actual-return computation (needs transaction-history completeness — Phase 2), UCITS ETF cards (Phase 2 after the data spike), 2028 scenario modeling (law still pending), automated stock-plan sync, mobile parity, B2B.

### Phase 2 — Deepen (post-launch, sequenced by observed pull)
- **OWR computation** (the killer tax feature: actual-vs-forfait for the full book, filing-ready numbers) — flagship of the April calendar moment.
- **UCITS/ETF analysis artifact** — after the data spike (below); look-through exposure, overlap, TER drag, dividend-leak, domicile.
- 2028 Wet werkelijk rendement scenarios (once the Eerste Kamer settles the text).
- Hedging-literacy module expansion (collar mechanics calculator — generic, C2-safe).
- B2B2C employer pilot (2–3 Amsterdam scale-ups, equity-education benefit) — channel test only.
- Second jurisdiction feasibility (DE or BE) — proves/disproves the E2 pluggable architecture.

### Spikes (run during Phase 0, before Phase 1 commitments)
1. **Stock-plan export formats:** collect real Schwab/MSSB/Fidelity statements from concierge users; determine parse coverage and where manual entry is unavoidable.
2. **UCITS data source:** evaluate sources for UCITS holdings/look-through/TER (FMP coverage of IE/LU ETFs, openfigi mapping, alternatives); cost and licensing.
3. **Counsel session** (C-rules + MAR template + marketing copy), scheduled so findings land before Phase 1 build of E7.

## 9. Metrics

- **North star: Decision Coverage** — % of the user's book value under a current, user-authored, recorded decision (the ACC concept, generalized to this surface). Paired activation metrics: book connected %, stock plan imported %, first-session completion %, first-decision capture %.
- **Retention proxies:** trigger opt-in rate, session return rate at second vest, month-4 logo retention (annual billing makes month-13 the true test — instrument early proxies).
- **Honesty metrics (product truth):** % of sessions ending in *reasoned* decisions incl. holds; time-to-decision; % of fired triggers that get a session response.
- **Anti-metrics (things we refuse to optimize):** session frequency for its own sake, alert volume, verdict agreement rate (users disagreeing with Dawo and recording why is a *success*).

## 10. Risks and mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Stock-plan import friction kills the vest trigger | High | Phase-0 spike with real statements; manual schedule entry as floor; vest-confirmation UX tolerant of lag |
| One-shot audit behavior (no recurring pull) | High | Phase-0 gate explicitly measures it; calendar + triggers designed as the recurring spine; kill criterion pre-committed |
| €25/mo unproven in EU | High | Charge from day one in concierge; annual-only discounting; positioning discipline (vs advice, not trackers) |
| UCITS half of the book unserved at launch | Medium | Honest scope: X-ray covers ETFs objectively at launch (exposure/overlap need no verdict); ETF cards in Phase 2 |
| Advice-line drift in copy/UX as the product evolves | Medium | The C-rules table as a PR-review checklist; counsel review before launch; no growth experiments touching C2–C5 surfaces without review |
| NL-only ceiling | Medium | E2 pluggable architecture enforced from v1; Phase 2 second-jurisdiction feasibility; expat wedge itself is multi-country in origin (portable trust) |
| 2028 law changes shape (Eerste Kamer amendments) | Low | Scenario feature deferred until text settles; calendar copy stays factual |
| Fund-research surfacing attracts MAR scrutiny | Low | Triage (§6), disclosure block (E7), no performance framing (C8) |

## 11. Decision log (what this proposal fixes vs the original thesis)

1. "Rebalance if needed" → **user target + objective drift** (C3). Dawo never proposes the target.
2. "UCITS-mapping for the proceeds" → **category-level education + uniform comparison** (C4), no default fund, no placement economics (C5).
3. "Fund research surfaced" → **triaged** (§6): symbol verdicts, factor lens, macro context, verifiability layer in; pod books, optimizer internals, short/derivative research, performance framing out.
4. Stock-plan "connection" → **import-first** (CSV/statements + manual schedule), sync deferred; treated as the top product risk, not an integration detail.
5. "Research on all held investments" → equity cards at launch; **ETF analysis is Phase 2** behind a data spike; the health readout covers ETFs objectively from day one.
6. Revisit triggers → **user-authored conditions with fact-only notifications** (C10).
7. Build gated on a **paid concierge cohort** with pre-committed gates and a kill criterion — no Phase 1 code before Phase 0 passes.

---

## 12. Product-Review And HF V15 Controlling Amendment

**Amendment date:** 2026-08-18

**Classification:** Product-plan correction following the independent Codex
adversarial review and the HF V15 terminal diagnosis

**Status effect:** This proposal is a validation plan, not an approved Phase 1
build. Where this amendment conflicts with Sections 1-11, this amendment
controls. It preserves the original proposal as decision history.

### 12.1 Corrected Product Thesis

A market exists for help with concentrated positions, equity compensation,
tax consequences, and consequential self-directed decisions. That category
evidence does not yet prove demand for Dawo's specific governance product.

The initial product is therefore a bounded, event-driven **Concentrated Position
Decision Review**, delivered at onboarding, a vest, a liquidity event, or a
declared review trigger. Portfolio aggregation, the calendar, research evidence,
and the decision record are supporting capabilities. They are not separate
products and are not evidence that a recurring subscription is wanted.

The customer outcome is a reliable reconstruction of the decision, its feasible
paths, consequences, uncertainties, and a customer-authored record. Dawo may not
claim that its research predicts returns, identifies the correct transaction, or
recovers the average investor behavior gap.

### 12.2 Capability Truth After HF V15

| Product capability | What the evidence supports | Product rule |
|---|---|---|
| Hybrid Lead Analyst | It can assemble source-linked, two-sided company evidence and fail closed | Present it as an evidence brief, not a return forecast or recommendation |
| Absolute-return forecast | No calibrated next-365-day total-return distribution exists | No target price, expected one-year return, or probabilistic upside/downside claim |
| Bull/bear cases | Structured evidence exists, but terminal-field finalization required deterministic recovery | Surface provenance and abstention; complete synthetic interface tests before product use |
| Filing retrieval | BM25 beat or matched the tested MiniLM/fusion challengers | Use BM25 as incumbent; do not market generic semantic AI as a quality advantage |
| Filing calculations and multi-document joins | The tested Haiku reader was unreliable on hard calculations and joins | Use deterministic arithmetic and filing-join tools; a model may summarize their outputs |
| QV and quality evidence | Historical diluted EPS and accounting-context lineage remain incomplete | Do not surface factor-quality claims derived from the affected history until the PIT gate passes |
| Chronos and blind reconcile | Prospective outcomes have not matured | Do not surface as product forecasting capabilities or performance proof |
| Abstention | The system correctly withholds unsupported return semantics | Make `unavailable`, `insufficient evidence`, and `not comparable` first-class customer states |

The Research Card in Sections 4-6 is consequently renamed **Company Evidence
Brief** for the validation product. It may contain sourced operating facts,
capital-allocation facts, explicitly attributed bull and bear cases, known
catalysts, falsifiers, and missing-evidence notices. It may not contain a
personalized action, an uncalibrated return distribution, or language implying
that a sealed record is proof of investment skill.

### 12.3 Deterministic Product Boundary

Every checkable customer number must be computed by a deterministic, tested
path with source lineage. This includes holdings, grants, vest quantities,
prices, FX, tax inputs, concentration, scenarios, fees, and historical losses.
Language models may organize evidence and draft explanations, but may not create,
repair, or silently infer a missing number.

The product must preserve:

- the exact source and as-of time for each number;
- the calculation convention and currency;
- confidence or reconciliation status;
- explicit unknowns and missing fields;
- corrections without erasing the original customer-visible record; and
- a content-sanity view for imported statements and material calculations.

Hash verification remains an optional proof detail. The primary customer
experience is a clear source, date, convention, and correction history. The
product must not ask customers to understand internal governance machinery in
order to trust an ordinary calculation.

### 12.4 Regulatory Route Before Product Direction

The core value and the principal blocker remain the same: a personalized
keep/trim/exit/hedge conclusion may be regulated advice even when the user clicks
the final choice and Dawo never executes a trade. Disclaimers and user authorship
do not settle the substance of the interaction.

Phase 0 must test two explicitly separated routes with Dutch counsel:

1. **Information route:** deterministic facts, generic path education, uniform
   Company Evidence Briefs, user-defined targets, and customer-authored decisions,
   with no personalized directional conclusion.
2. **Regulated route:** the same evidence package delivered through an authorized
   partner or other counsel-approved structure capable of giving the conclusion
   customers may actually be buying.

No public launch, action-oriented copy, or instrument-specific personalized
direction proceeds until one route is documented and accepted. The concierge may
test workflow and willingness to pay only inside the reviewed boundary.

### 12.5 Revised Phase 0 Gates

Phase 0 now answers three questions before Phase 1 construction.

#### Gate P0-A: Paid Demand And Distribution

- Recruit through a measurable vest, concentration, tax, or liquidity-event
  channel; record the eligible audience, offers, purchases, completions, refunds,
  and referrals.
- Test the review as an episodic purchase at predeclared price cells, including a
  materially higher consequential-decision price than the original EUR 99 cycle.
- Treat subscription intent as a hypothesis. Do not launch recurring pricing
  until customers return at a later real decision moment or pay for a refresh.
- Ask which component caused purchase: reconciliation, tax consequences,
  scenarios, company evidence, human/regulated conclusion, or decision record.

**Pass condition:** real purchases and completed reviews demonstrate demand for
the whole decision job, not merely stated interest in a free portfolio X-ray.
Exact sample, conversion, and price thresholds must be frozen before recruitment.

#### Gate P0-B: Regulatory Product Route

- Obtain written counsel analysis of the complete session, not isolated copy.
- Select the information route, regulated-partner route, or stop.
- Validate the MAR and marketing treatment of disseminated Company Evidence
  Briefs and their historical ledger.

**Pass condition:** the route permits a product that customers in Gate P0-A
actually valued. A legally clean product stripped of the purchased job does not
pass merely because it is compliant.

#### Gate P0-C: Reliable Delivery Economics

- Reconcile holdings, grants, tax lots, currencies, and vest events with no
  unresolved material discrepancy hidden from the customer.
- Track correction rate, customer disputes, analyst minutes, model and data cost,
  counsel or partner cost, and support time per completed review.
- Require review of every material tax convention and make estimates visibly
  provisional where the source cannot support filing-grade output.
- Produce contribution-margin estimates at every tested price, including the
  cost of human or regulated review where required.

**Pass condition:** the service can be delivered accurately at positive
contribution margin and has a credible path to the target software-assisted
margin. One material silent position or tax error fails the affected review and
must enter the correction ledger.

Phase 1 begins only if all three gates pass. Failure causes an explicit stop or
the separately declared advisor-tool pivot; it does not justify building the
broader consumer platform on hope.

### 12.6 Revised Build Order

1. **Concierge decision-review kit:** deterministic account/grant truth, bounded
   scenario and loss analysis, tax-convention worksheet, Company Evidence Brief,
   customer decision record, and correction ledger.
2. **Validation instrumentation:** offer-to-purchase funnel, component pull,
   delivery time/cost, disputes, corrections, and repeat-event behavior.
3. **Regulatory delivery adapter:** information-only presentation or regulated
   partner handoff, selected by Gate P0-B.
4. **MVP orchestration:** build the session, importers, calendar, and triggers only
   after P0-A through P0-C pass.
5. **Recurring product:** add subscription pricing only after observed return at a
   second genuine decision event.

Strategy Lab, public performance proof, broad per-holding AI analysis, automated
directional alerts, and a general wealth dashboard remain outside the initial
product. The advisor-tool route is a predeclared pivot, not a parallel roadmap;
it may consume no more than the separately approved product-effort cap.

### 12.7 Revised Product Metrics

The long-run north star may remain Decision Coverage, but it cannot validate the
initial product by itself. Phase 0 reports:

- qualified-event offer-to-paid conversion;
- completed decision reviews and refund rate;
- material reconciliation and tax-error rate;
- percentage of numbers with complete source lineage;
- customer-rated decision clarity before and after the review;
- which component drove purchase;
- delivery cost and contribution margin per review;
- repeat paid use at the next real decision event; and
- regulated-partner or counsel exceptions.

Model verbosity, number of seals, report length, user agreement with the analyst,
and recorded decisions created by UI pressure are anti-metrics.

### 12.8 Top Three Blockers And Decision State

1. **Regulatory product design:** choose a route that can deliver the valued job,
   not merely a compliant shell.
2. **Differentiated paid demand and distribution:** prove that the decision review
   wins purchases against existing portfolio tools, a planner, an accountant, or
   inaction.
3. **Reliable delivery economics:** demonstrate accurate cross-account, grant,
   tax, and evidence work at positive contribution margin.

Until these close, Dawo has a credible problem thesis and a bounded validation
program, not product-market fit and not an approved software build. The HF V15
result improves the plan by making the product's evidence boundary more honest;
it does not weaken the concentrated-position problem or validate the proposed
commercial solution.
