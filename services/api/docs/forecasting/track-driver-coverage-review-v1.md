# Review — driver coverage across the research tracks

**Written 2026-08-20 · branch `claude/execute-review-actions` · zero LLM spend · read-only.**

A cross-cutting review, not a new experiment. It asks one question of every track in the
program — *which driver of asset prices is this track a bet on?* — and reports where the
coverage is thick, where it is empty, and where a track is measuring something other than
what it claims.

The frame is deliberately external: a plain decomposition of what moves prices, applied to
the repo from outside rather than derived from it. The value of an external frame here is
that the program's own gates test each track against **the existing book** (correlation,
incremental IC, admission), which catches redundancy after the fact but cannot say where to
look next. A driver map can.

**Provenance.** Every claim below is either (a) verified against code in this session, (b)
cited to a ledger doc or result in this repo, or (c) marked as judgement. Section 9 lists
exactly which is which. Where a memo and the code disagreed, the code won — the same lesson
`result-review-actions-execution-2026-08-19.md` §5 records.

**Basis — what this review did and did not read.** Repo `project_owner-ullas/invest-copilot-v1`
(`origin`; the stale `dawo` remote is configured and was not read). Working tree at
`claude/execute-review-actions` @ `d3ccecb7`, which is `main` + 6 commits and **0 behind**
`main`. Verified present and merged into that HEAD: the Dalio Phase 0/1 macro spine, S1/M1/T1,
macro pattern mining, the feasibility study, the reverse-DCF fix chain, and the calibration
work — each checked with `git rev-list HEAD..<branch>` returning 0.

**Excluded, and material:** `origin/codex/hybrid-lead-analyst-remediation` — 15 commits, 545
files, +90,863 lines, dated through 2026-08-20 — is **not** in this HEAD. It contains
`fund_policy/program4_lead_analyst_derived_view.py` plus a reconciled-LA prereg/forward-ledger
chain that bears directly on §6.3, and a V22 Layer-1 data bed (BIS / IMF WEO / WDI panels) that
expands macro coverage beyond what §2 records. **§6.3 and the Lead Analyst row in §8 should be
treated as describing this HEAD only, and re-read against that branch before being acted on.**
Also excluded: `origin/claude/la-stack-review` and `origin/codex/v22-rank3-isolated-worktree`
(1 commit each, peripheral).

One claim was re-checked against the excluded branch and survives: the Tier-3 series in §4
(auction bidder shares, SOMA, `WALCL`, MTS) are read there by `macro_cycle_state` and the
ingest client only — no new consumer.

---

## 0. Executive summary

1. **The stack is overwhelmingly a bet on Tier 2 (cash flows / earnings). Tier 1 (the
   discount rate) is absent from selection entirely** — verified in code, not inferred. This
   was defensible while the objective was a market-neutral book, where rates are common-mode
   and cancel in the demean. `plan-risk-core-and-conviction-sleeve-2026-08-20.md` moves the
   objective to a long-only cap-weighted core, and at that point the discount rate stops
   cancelling and becomes the largest term in the return. Nothing is currently pointed at it
   on the selection side. **That plan's Part A was refuted by its own first test the same day**
   (`d3ccecb7`): the base delivered 2.9pp less return, 1.2pp worse drawdown and a lower Sharpe
   than the market, through a benchmark-substitution error — three component benefits each
   measured against a different baseline, then stacked and read as an index-relative promise.
   The directional-objective point below is unaffected, and the refutation sharpens it: the
   plan's core was assembled from cross-sectional and active measurements with no term for the
   driver that dominates a directional book.
2. **Tier 3 (liquidity / flows) is the emptiest column, and the data for it is already
   ingested and unread.** Dalio Phase 0 landed central-bank balance sheets, SOMA, MTS
   interest expense, TIC, and TreasuryDirect auction bid-to-cover and indirect/dealer bidder
   shares back to 2001/2008, with documented `published_at` lags. No module consumes any of
   it. Auction bidder composition is a direct read on foreign demand for duration — the
   mechanism behind term-premium repricing — and it is sitting in `macro_country_series`.
3. **The program already derived the driver taxonomy empirically and stopped one step
   short.** Sprint 1 of the breadth-gap plan rejected credit-spread, breakeven-inflation and
   curvature books for `corr_book` 0.35–0.47 or split-half instability, and recorded the
   correct conclusion: *the cleanest new breadth is genuinely-different drivers (positioning,
   time, crowding), not more rates-level timing.* That is the taxonomy, discovered the
   expensive way. It was used to admit one pod and then not generalized.
4. **The product tracks fail on the two rules that sit above the driver tiers — surprise and
   horizon** — and both failures are already measured in this repo. The LA runs 9.5% direction
   disagreement with the street at a 9.7% median level gap (anchored); XE runs 72% direction
   disagreement at a near-constant −25.8% offset (biased). Targets are undated blends of
   5y-DCF, NTM multiples and 12m price targets.
5. **The measurement apparatus is the strongest part of the program and should be the model
   for the rest of it.** Benchmark-relative rescoring, deflated Sharpe, held-out time *and*
   countries, power computed before bars are fixed, `kernel_fingerprint()`, `effective_config`,
   and executed kills. The recommendations below are mostly *point the existing apparatus at
   an uncovered driver*, not *build new apparatus*.

---

## 1. The frame

Price is expected cash flows over a discount rate, times what flows are willing to pay for
that. Every driver is an input to one of those three terms.

| Tier | Driver family | Horizon where it dominates |
|---|---|---|
| T1 | Discount rate — real yields, term premium, credit spreads, ERP | 1–6 months, and all of the long-only return |
| T2 | Cash flows — nominal growth, margins, revisions | 1–3 years |
| T3 | Liquidity / flows — CB balance sheet, fiscal impulse, buybacks, passive, systematic | days to months |
| T4 | Positioning — what is already priced | sets the *asymmetry* of response, not the level |
| T5 | Policy — monetary, fiscal, tax, trade, institutional credibility | acts mostly through T1/T2 |
| T6 | Shocks / risk premia — geopolitics, oil, credit events | transient unless they transmit to T1 or T2 |
| T7 | Structural — productivity, demographics, market structure | decades |

Two rules sit above the tiers and are not themselves tiers:

- **Surprise, not level.** Only the deviation from what is priced moves anything. A signal
  built on a level is a bet that the level is not already in the price.
- **Horizon determines the driver.** A forecast that does not name a horizon does not name a
  driver either, and cannot be scored.

Two decompositions matter for anything single-name: an individual stock's variance is
typically 25–50% market beta plus sector and factor exposure, with idiosyncratic content well
under half. And the index-level question (T1 + aggregate T2 + T3) is a different question
from the cross-sectional one.

---

## 2. Coverage map

> **CORRECTION (2026-08-20, after building `driver_map` and running it on the real pod
> correlation matrix).** Claims in this document that T1 was "one bet" / "four occupants at
> pairwise 0.35-0.47" were **WRONG**. Measured on the real pod return series, the five T1
> books run within-tier mean |rho| **0.083** (max pairwise 0.152) - genuinely decorrelated.
> The 0.35-0.47 figures are `corr_book` for the *rejected* Sprint-1 candidates against the
> whole combined book, a different quantity; conflating the two produced a crowding claim
> the data does not support. Caught by the instrument on its first real run.
>
> **Survives:** T3/T5/T7 empty (the actual coverage finding); the
> same-driver-different-slot argument; and re-slotting the rejected rates books - but
> because a Layer-1 *state* feeding sizing is not judged on `corr_book` at all, not
> because T1 is crowded.

The central artifact of this review. "Occupied by" lists what actually bets on that driver
today; standing is as of this branch.

| Tier | Occupied by | Standing |
|---|---|---|
| **T1 discount rate** | `forward_model` WACC (live 10y rf + `equity_risk_premium` implied ERP); `wacc_risk_premium_curve`; `carry_curve`, `credit_carry`, `fx_carry`, `macro_rotation`, `country_rotation`; `mvf_mo` overlay | **Valuation only, plus sizing. Nothing in selection.** Five occupants, measured mean \|rho\| **0.083** — decorrelated, NOT one bet (see correction) |
| **T2 cash flows** | QV factor leg, XE reverse-DCF, LA pipeline, consensus/segments/transcripts, S1, `industry_outlook`, assumption-formation seat, `revision_pod`, PEAD | **Thick — and the only column that is.** Almost all of it is built on levels; the one surprise-shaped construct is the assumption value gap |
| **T3 liquidity / flows** | NSI factor seat (buyback, cross-sectional only); `fund_flow_engine`, `regional_flow`, `dealer_gamma`, `options_flow_sentiment` (options pod de-admitted for lookahead); `ftd_pod` | **Nearly empty.** Index-level liquidity is entirely absent. Dalio Phase 0 ingested the inputs and nothing reads them |
| **T4 positioning** | `cot_positioning` (admitted book #8); `consensus_independence` telemetry; P1 priced-in gap | **One pod, one telemetry, one blocked engine.** P1 is the most framework-aligned thing in the program and is blocked at its precondition |
| **T5 policy** | `macro_cycle_state` STDC/LTDC/MP ladder, fiscal identity; `macro_prob_claims_v2`; `geopolitics_engine` | Built as state, correctly not as signal. Sanctioned read path empty — nothing writes `governance_status='accepted'` |
| **T6 shocks** | `long_vol_tail_mt`, `mvf_mo` crisis gate, pod crisis-stress panels | **Best-covered non-T2 column.** VIXM mean crisis +22.1%; overlay cut vol −23% and maxDD −5.4pp |
| **T7 structural** | T1 theme branches (AI H1/H2), hype-state records | Frozen, forward-only, resolutions 2027–29. Correctly scoped |

**The shape of the map is the finding.** One thick column, one empty column whose data is
already paid for, and a positioning column with a single clean occupant.

---

## 3. Tier 1 is absent from selection — verified

`app/engines/screener.py:2039`:

```
score_total = w_growth·growth + w_mom·momentum + w_value·value + w_quality·quality − w_risk·risk
```

with weights `{growth .2857, value .2857, mom .1429, quality .1429, risk .1429}`
(`screener.py:111-115`). No rate, spread, or ERP term. Greps for `macro_regime_tilt`,
`macro_factor_tilt` and `layer_a` against `qv_pod.py`, `factor_library.py`, `combined_book.py`
and `det_levers.py` return nothing. The equity leg has no discount-rate input of any kind.

The one place the discount rate does enter is the DCF: `forward_model.py:1037-1119` takes a
live risk-free (FRED, via the macro overlay when enabled) and adds `beta × erp + size_premium`,
with ERP computed daily by `equity_risk_premium.py` as the Gordon-equivalent of Damodaran's
implied ERP — augmented cash yield plus long-run growth minus the 10y. Using an *implied* ERP
rather than a historical average is the right construct and better than most commercial
models. `wacc_risk_premium_curve` (per-year premium term structure) is more sophisticated
still.

So the valuation layer is Tier-1-aware and the selection layer is not.

**Why this mattered less than it now does.** For a dollar-neutral, sector-neutral book, a
common-mode discount-rate move cancels. The measured record supports having ignored it:
`layer_a` scored raw IC −0.031 in the af-blend residualization, and macro-pattern-mining found
credit-level → equity ICs dead post-2013 at per-series granularity (train −0.07…−0.12,
verify ≈0.00). Cross-sectional rate tilts have been tested and are null. That is a real result
and it should be cited against any future cross-sectional rate tilt.

**Why it matters now.** Three of the four things the risk-core plan proposes to keep are
directional: a cap-weighted core, a crisis hedge sleeve, and direct indexing. (Part A of that
plan is under amendment — see Basis — but the directional objective stands, and its refutation
is itself a reference-point failure of the kind §6 describes.) For a directional book the
discount rate is not a tilt to be tested cross-sectionally — it is the dominant term in the
return, and the correct expression is **state and sizing, not selection**. That expression
already exists and is measured (`mvf_mo`, §2 T6). The gap is that it is not wired to the core
the plan is now proposing to build, and the review's A.2.2 stress panel would be the natural
place to establish whether it should be.

**One consequence worth stating plainly.** The XE kernel's defect is a Tier-1 attribution
failure, not a growth-model bug. `expectations_inversion` can place a valuation premium in
exactly one lever — revenue `g0` — because share count is fixed, terminal margin is
regularized to current, and there is no multiple re-rating and no discount-rate channel. A
premium that is genuinely part duration and part discount rate therefore has nowhere to go but
growth. The measured signature is exactly what that predicts: Industrials −46.3%, Healthcare
−43.8%, Technology −38.4% against Energy +5.4% and Basic Materials +27.9%. Fixes #1 (buyback,
a T3 channel), #2 (exit multiple, the terminal quality/duration channel) and #3 (quality WACC,
the actual T1 channel) are each a missing channel being restored. That #3 measured real but
small *because production betas compress toward 1.0* (KO at 0.95, not ~0.6) is itself a T1
measurement problem: a short-window beta is a poor proxy for cash-flow duration, which is what
the channel needs.

---

## 4. Tier 3 — the data is ingested and unread

`dalio-macro-engine-program` Phase 0 landed, live-verified, with `published_at` on every row:

| Series | Coverage | Consumer |
|---|---|---|
| TreasuryDirect auction bid-to-cover | 2001+ | **none** |
| Auction indirect / dealer bidder shares | 2008+ | **none** |
| NY Fed SOMA | 2003+ | **none** |
| FRED `WALCL` / `ECBASSETSW` / `JPNASSETS` | 1999+ | **none** |
| MTS interest expense, debt-to-penny | — | **none** |
| COFER reserve shares | 1999+ | **none** |
| BIS total credit, DSR, credit gap, CBPOL | 1947+ / 1954+ | `macro_cycle_state` (withheld — see below) |

The BIS series do have a consumer, but `macro_cycle_state` writes content-addressed rows to
`research_candidate_unaccepted` and readers see nothing until acceptance — and **nothing in the
codebase writes `governance_status='accepted'`**, so the sanctioned read path is permanently
empty by construction. That is recorded in `feasibility-1-3y-prediction-engines-v1.md` as a
governance gap to decide; it is also, in driver terms, the reason a built T5 column reads as
empty downstream.

Auction bidder composition deserves singling out. It is a weekly-to-monthly, free, PIT-lagged,
direct measure of who is absorbing duration — the cleanest available proxy for the term-premium
channel that dominates long-only equity returns when it moves. It is structurally unlike
anything else in the book. It has never been tested.

**The right first use is the hedge role, not an alpha book.** `pod_admission` applies no Sharpe
bar to `role='hedge'`, and the `mvf_mo` overlay is already the machinery for turning a state
read into sizing. A liquidity state feeding leverage is power-feasible in a way a liquidity
alpha book is not.

---

## 5. Admission tests redundancy, not coverage

`combined_book.pod_admission` and `pod_admission_policy` route by `role`
(`alpha` / `diversifier` / `hedge`) and gate on correlation to the existing book, tail-conditional
correlation, crisis-stress coverage, leave-one-out risk reduction and deflated Sharpe. It is a
good gate. It answers *does this add to what we have*.

It cannot answer *what are we missing*, and the cost of that shows up as repeated discovery of
the same block structure. Sprint 1 built and rejected three rates-family books before recording
that the rates complex was more crowded by existing pods than the plan assumed. Extension 3
tested four equity-selection signals and rejected all four as correlated to a book that already
contained their information.

**Recommendation: add a `driver` field to the pod registration schema**, enumerated over T1–T7,
recorded alongside `role`. Two immediate uses:

- A coverage readout — which tiers are occupied, by how many books, and (the block-structure
  test) what the within-tier correlation is. On today's book that readout would show T1 with
  five occupants — which measurement showed are decorrelated (mean |rho| 0.083), refuting the
  crowding claim this review originally made — and T3 with zero.
- A candidate filter *before* build. Sprint 1's three rejects were all T1; the map would have
  predicted the crowding before the work was done.

This is a schema and a readout, not a new statistical instrument. It composes with the existing
gate rather than replacing it.

---

## 6. The product tracks violate the two rules above the tiers

### 6.1 Surprise

| engine | n | median \|target − street\|/street | direction disagreement | our gap vs street |
|---|---:|---:|---:|---:|
| `lead_analyst` | 21 | **9.7%** | **9.5%** | +22.8% vs +69.2% |
| `expectations_engine` | 82 | 48.1% | 72.0% | −25.8% vs +24.6% |

Recorded verdict, which this review endorses without amendment: *neither engine is currently a
second opinion — one is anchored, the other is biased.*

The anchoring is structural at the number level rather than incidental: the street price target
is an explicit blend leg at w 0.25–0.30, the forward-PE and PEG legs are consensus-EPS-derived,
DCF base growth defaults to consensus, and the scenario ladder maps bear/base/bull onto the
street's low/mean/high. An output constructed that way carries near-zero surprise content by
design, and the differentiation lands in prose — the one place it cannot be scored.

The bias is the mirror failure: a near-constant offset is a level error, and a level error
carries no more information than an anchor does. `consensus_independence`'s pre-registered gate
reads ρ 0.49 as "independent" and, as written, cannot distinguish orthogonal insight from a
constant offset. That is a gate specification issue worth fixing before the telemetry is
re-read post-hygiene.

R7 (blind-then-reconcile: form assumptions with consensus and price withheld, reprice
deterministically, then reveal and reconcile) is the structurally correct answer, and
sequencing it behind the kernel repair was right — repricing through a kernel that marks
quality compounders down 40–60% would measure judgement through a broken lens.

### 6.2 Horizon

Recorded in the LA stack review: targets are **undated blends of 5y-DCF, NTM multiples and 12m
street price targets**. Those are three different horizons with three different dominant drivers
— at 12 months T1 and T4 dominate, at 5 years T2 and the entry multiple do. Averaging them
produces a number that is a forecast at no horizon and is therefore not scoreable, whatever the
scoring harness reports.

The NEUTRAL band is the same defect one level down. A fixed ±5% band produced a 24.0% hit rate
that barely moved (→24.4%) under benchmark-relative rescoring — correctly diagnosed at the time
as *the band width, not the reference point*. A band that scales with neither realized
volatility nor horizon is not a prediction interval.

### 6.3 A live configuration incoherence in the same family

`effective_config` (2026-08-19) found `la_view_derivation` **FAIL**: the LA system prompt states
unconditionally that the view is derived server-side by `finalize_report`, while
`_reconcile_enabled()` reads `LA_RECONCILE_VERDICT`, which **defaults off**. The model is told
its view will be overridden and it is not.

In driver terms this is worse than either branch would be alone. Deterministic derivation from a
probability-weighted expected price is a coherent T2 claim. An LLM-authored view is a coherent
judgement claim. What ships is the second while the prompt conditions the model as though the
first were true — so neither claim is cleanly measurable, and any verdict-skill number computed
across that boundary is a mixture of two régimes.

---

## 7. What the benchmark-relative work established

`verdict-skill-measured-benchmark-relative` is the strongest single piece of work in the corpus,
and it is a direct empirical confirmation of the beta decomposition in §1.

| verdict | n | hit, absolute | hit, vs benchmark |
|---|---:|---:|---:|
| POSITIVE | 256 | 53.9% | **43.0%** |
| NEGATIVE | 379 | 47.2% | **59.4%** |

Changing the reference point inverted exactly the two cases the decomposition predicts: POSITIVE
calls were "right" via market beta and mostly failed to beat the index; NEGATIVE calls were
genuinely right and had been penalized by a rising tape. Directional calls overall: 51.8% at
average excess of exactly 0.00%. Conviction Brier 0.284, worse than always answering 50%; stated
70 has earned ~43.

Publishing that about one's own product, and then gating `CONVICTION_CALIBRATION_ENABLED` off
rather than shipping a single-regime Platt fit as measured truth, is the clearest evidence in
this repo that the research process is real. The ISO-week-vs-calendar-month cohort bug — where
one April batch presented as three cohorts and wrongly self-activated the gate — being caught,
corrected and recorded is the same discipline.

---

## 8. Per-track assessment

Grades are for **construction** — design, instrumentation, honesty of the gate — not for
outcome. Several well-constructed tracks correctly produced nulls; that is the apparatus
working, and it is graded as such. Current standing is reported separately.

| Track | Driver | Construction | Standing |
|---|---|---|---|
| Measurement / validation apparatus | cross-cutting | **A** | Benchmark-relative scoring, deflated Sharpe, `design_power`, `kernel_fingerprint()`, `effective_config`, executed kills, random controls scoring null |
| Multi-strat pod book | T6, partial T3/T4 | **A−** | **0 of 9 clear the rebuilt admission gate** (deflated Sharpe, or fail-closed on incomplete evidence). Correctly re-framed as ~40% vol/drawdown reduction, no Sharpe lift |
| Macro cycle-state + `mvf_mo` overlay | T1/T5/T6 → sizing | **B+** | Overlay measured −23% vol, maxDD −23.0%→−17.6%. Registered, unsealed. Sanctioned read path empty pending an acceptance writer |
| Deterministic QV equity leg | T2 cross-sectional | **B** | **alpha 0.29%/yr, t 0.30** after full correction — an exact null. Rank IC 0.0376. NSI sits on its multiplicity boundary (t 2.725 vs 2.734 required). Live defect: `QV2_MODEL_VERSION` hardcoded pre-remediation |
| LLM-alpha / assumption-formation seat | T2 as surprise | **B** | orth-IC 0.106, CI [0.067, 0.144], survives residualization vs QV+mom+LayerA. **The only measured orthogonal alpha in the program.** Quarantined in eval + sealed paper book |
| 1–3y engines (S1/P1/M1/T1) | T2 / T7 | **B−** outcome, **A** conduct | S1 dead 0/6 → climatology is the official prior. P1 blocked at its precondition. M1 ships climatology-only after failing held-out countries. T1 frozen forward-only |
| Expectations Engine (XE) | T2, missing T1 | **C** | Kernel misattributes T1 to T2 (§3). Fixes #1+#2 live in prod; #3/#2b built and correctly held off. Serves the live product path |
| Lead Analyst pipeline | T2, no horizon | **C−** | Anchored (§6.1), horizon-confused (§6.2), `la_view_derivation` incoherent (§6.3). Coverage effectively dark. Calibration loop closed only in July |

Three specific credits worth recording, because they are the parts most likely to be
under-valued from inside:

- **S1's negative result is load-bearing and should be cited outward.** *Industry growth
  mean-reverts; climatology beats persistence at 1y and 3y* is the "levels are already priced"
  rule confirmed on 175,768 firm-years. It argues against any trend-extrapolating assumption
  anywhere in the stack, including the LA prompts, and it creates a hard null an LLM claim can
  be scored against.
- **The lookahead work is ahead of the published field.** Cutoff leakage measured rather than
  assumed, PIT prompting shown cosmetic (Jaccard 0.43–0.54 with the model self-reporting
  compliance while reciting future winners), leakage shown to scale with capability, and the
  correct consequence drawn — LLM selection accrues forward-only.
- **Power before bars.** `design_power` establishing that both recorded KILLs were made at ~30%
  power, and that clearing 0.90 would need 112 and 175 years respectively, converts two false
  negatives into two open questions. Most shops never find this out.

---

## 9. What this review does and does not establish

**Verified in code this session:** the `score_total` composition and weights
(`screener.py:2039`, `:111-115`); the absence of any macro/rates term in `qv_pod`,
`factor_library`, `combined_book`, `det_levers`; the WACC risk-free and ERP plumbing
(`forward_model.py:1037-1119`); the ERP construction (`equity_risk_premium.py`); the pod
inventory (`app/evals/*_pod.py`) and allocator registration (`book_registry.py`).

**Cited to the repo's own ledger, not re-derived:** every performance, IC, correlation, Brier
and power number in this document. Sources are `result-review-actions-execution-2026-08-19.md`,
`result-sector-trajectory-v1.md`, `result-macro-pattern-mining-v1.md`, `result-macro-overlay-v1.md`,
`feasibility-1-3y-prediction-engines-v1.md`, `plan-risk-core-and-conviction-sleeve-2026-08-20.md`,
and the memory record for the LA stack review, benchmark-relative skill, consensus independence,
XE premium attribution and the breadth-gap sprints.

**Judgement, and arguable:** the tier taxonomy itself and the assignment of tracks to tiers; the
grades in §8; the claim that auction bidder composition is the highest-value unread series; the
claim that T3 is the emptiest column rather than T4.

**This review establishes no new empirical result.** It tests nothing, and nothing in it should
be cited as evidence for or against any signal. Its only claim is about *coverage* — which
drivers the existing evidence speaks to and which it is silent on. In particular, the assertion
that a liquidity book would add something is a hypothesis with no measurement behind it and
must clear the same admission gate as everything else, at a pre-registered bar with power
computed first.

---

## 10. Recommended order

Ordered by value per unit of spend, all of which is zero or near-zero.

1. **Add `driver` to pod registration and emit a coverage readout.** Schema plus a readout;
   composes with `pod_admission` rather than replacing it. Turns the taxonomy the program paid
   for in Sprint 1 into a standing instrument (§5).
2. **Wire a consumer to the Dalio T3 spine, in the hedge role.** Auction bidder shares, SOMA,
   `WALCL`, MTS → a liquidity state feeding `mvf_mo` leverage. No Sharpe bar applies to the
   hedge role, which is what makes this power-feasible. Data is ingested, lagged and free (§4).
3. **Fix the horizon contract in the product before anything else there.** One target, one
   dated horizon, one band that scales with realized volatility and horizon. The NEUTRAL band
   at 24% is a measurement defect currently being shown to users as a verdict (§6.2).
4. **Resolve `la_view_derivation` in one direction and state which.** Either enable
   `LA_RECONCILE_VERDICT` or correct the system prompt. Until then no verdict-skill number is
   cleanly interpretable (§6.3).
5. **Seal and score `industry_outlook` against the S1 climatology null.** 35 forward claims
   written quarterly, nothing resolving them, and now a measured hard null to score against.
   The cheapest measured win in the corpus, identified twice, still unbuilt.
6. **Then R7, on the repaired kernel.** The only structural answer to consensus anchoring;
   prompt-level instruction to ignore the anchor is already proven useless (§6.1).

Items 1, 3 and 4 are hygiene and should not wait on the others. Item 2 is the only one that
opens a genuinely new driver, and it is the one most likely to be wrong — which is the reason
to run it in the role that does not require it to be right.
