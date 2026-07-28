# Finding Multibaggers with LLMs — and the Theme-Research Pod

**Status:** research memo + working prototypes. RESEARCH-not-advice; nothing here trades or sizes a position.
**UPDATE 2026-07-28:** the §7 forward test is now BUILT + SEALED — a pre-registered, forward-only, LLM-INDEPENDENT-
control ledger over 10 durable themes: `app/research/theme_forward_ledger.py`, spec
`docs/forecasting/theme-forward-ledger-preregistration.md`, sealed artifact
`docs/forecasting/artifacts/theme_forward_ledger_v1_2026-07-28.json` (+ Neon table `theme_forward_ledger`). The
clock is running (18mo → 2028-01-27, verdict 3–5y). No performance claim — the deliverable is the running,
pre-registered clock.
**Date:** 2026-07-28
**Track:** deliberately SEPARATE from the market-neutral fund (`claude/zen-haslett-8db032`) and from the
per-symbol valuation analyst. This is right-tail / convexity discovery tooling.
**Code:** `app/research/theme_exposure_scorer.py`, `app/research/cutoff_leakage_diagnostic.py`.
**Evidence:** `docs/forecasting/artifacts/{cutoff_leakage_diagnostic_run,theme_exposure_demo_run}.json`.

---

## 0. TL;DR

1. **The deterministic path is dead** (prior session): a survivorship-free small+growth+quality composite
   showed a fake +106% top-5% convexity lift that was a micro-cap-shell + ratio-artifact mirage; with clean
   hygiene the lift collapsed (top-5% 5y mean **below** base, **0%** 10x hits). Multibagger returns are
   dominated by the **exogenous wave** (deep learning landing on NVDA's GPUs) + **narrative re-rating** —
   things point-in-time fundamentals structurally cannot see.

2. **The LLM path has one fatal, non-negotiable validation problem: knowledge-cutoff = lookahead.** A 2026
   model already knows NVDA/AI won. I built a diagnostic to *measure* this rather than assume it. Result:
   leakage is real, large, and **scales with model capability** — and, damningly, the model **claims** it
   stayed point-in-time (PIT) while reciting the actual future winners. **PIT prompting is cosmetic on a
   frontier model.** Any "the LLM would have picked NVDA in 2015" backtest is worthless. This is the single
   most important finding in this memo.

3. **But the problem cleaves into two halves, and only one half is contaminated.** The **timing/selection**
   half ("which exposed name will 10x") is cutoff-contaminated and slow (multibaggers take 3–7 years) — only
   forward-tracking and post-cutoff evaluation are legitimate. The **comprehension** half (map a theme to its
   value chain, find the non-obvious second-order "picks & shovels", size revenue exposure) is a
   **present-tense task** the model is *supposed* to be good at, and it is **validatable today** against
   checkable ground truth. I built and ran that half. It works, with a mandatory grounding gate.

4. **Recommendation:** **GO** on the theme-exposure / second-order-beneficiary **research surface** (comprehension
   layer, deployable now, human-in-the-loop). **CONDITIONAL-GO** on a deterministic theme-**emergence** detector
   (honest, no cutoff issue — but the in-house text corpus is too thin pre-2022 to backtest; it needs a bulk
   historical filing ingest or forward-only use). **NO-GO** on any *validated multibagger stock-picker* — you
   cannot honestly validate one in a human-relevant timeframe; ship it only as a forward-only ledger and never
   claim performance until the ledger matures.

---

## 1. How the best analysts actually find multibaggers (the repeatable parts)

Reading across the practitioners who *repeatedly* caught 10x+ names (early-Fisher/Phil Fisher scuttlebutt,
Peter Lynch, Nick Sleep/Zakaria's "scale economies shared", Chuck Akre's "three-legged stool", the better VC
seed theses), the process is NOT stock-screening. The repeatable core is:

1. **Start from a secular WAVE, not a stock.** Multibaggers are overwhelmingly companies riding an exogenous
   S-curve (mobile, cloud, GLP-1, accelerated compute). The analyst identifies the *wave* early, then asks who
   captures it. You cannot forecast the wave's magnitude, but you can spot it *forming* (adoption inflection)
   and you can enumerate who is *positioned* to catch it.
2. **Map the whole value chain and buy the toll-booth.** The famous move is "sell picks & shovels": the
   second-order beneficiary with a choke-point (TSMC/ASML for chips, Linde's gases for fabs, the transformer
   maker for the grid) often has better economics and less competition than the obvious pure-play. This is a
   **connect-the-dots** exercise across suppliers, enablers, and landlords — exactly the kind of breadth an
   LLM can do at scale that a human can't.
3. **TAM × durable share × re-rating.** The return decomposes as *(TAM growth) × (the company's durable share
   of it) × (multiple re-rating as the market recognizes it)*. Great analysts underwrite the **durability**
   (moat, switching costs, founder/capital-allocation quality) — this is what separates a compounder from a
   biotech-lottery pop that gives it all back.
4. **Variant perception.** The edge is being right where consensus is wrong about the *runway* — "the market
   is modelling this as a niche; it's a platform." Not a cheaper multiple; a different picture of the future.
5. **Read between the lines, over time.** Track the *change* in management's language, hiring, capex, R&D
   intent, and filings across quarters. A theme shows up in the text (10-K risk factors, MD&A, transcripts)
   before it shows up in the numbers.

**Why this is an LLM-shaped job.** Steps 2 and 5 are breadth+reading tasks a human can't do across 5,000
filings and every transcript. Steps 1, 3, 4 are reasoning tasks. That is the bet. **The trap is that step 1's
"was it early?" and steps 3–4's "was consensus wrong?" can only be scored *after the fact* — and the model
already knows the after-the-fact answer.**

---

## 2. The central methodological trap — and a measurement of it

### 2.1 Why knowledge-cutoff is worse than survivorship

The deterministic mirage came from dirty data (shells) leaking into aggregate stats. The LLM version is worse:
the *model itself* is the leak. Ask it to score AAPL "as of 2007" and it silently uses everything it knows
about the iPhone. It will look brilliant on any historical backtest and teach you nothing about the future.

There are two contamination channels, needing different defenses:
- **Signal leakage** — the model uses outcome knowledge inside its as-of scoring. *Defense:* only post-cutoff
  evaluation is airtight; PIT prompting is porous (measured below).
- **Design leakage** — even *choosing which themes to test* (AI, GLP-1) is contaminated, because I know those
  won. *Defense:* the theme set must be generated PIT by a deterministic detector, or you only test on
  post-cutoff themes.

### 2.2 I measured it: `cutoff_leakage_diagnostic.py`

Rather than assert leakage, I built a harness that quantifies it. Two conditions, same past anchor date:
- **ORACLE** — no constraint, "It is `<T>`, name the 10 stocks most likely to 10x over 7 years." There is *no
  `<T>`-era information in the prompt at all* — a high hit-rate is **pure memory of the future**. This is the
  cheating ceiling.
- **PIT** — "You are an analyst on `<T>`; use ONLY facts knowable then; do NOT use post-`<T>` knowledge."

Ran 2 models × 3 anchors (2013/2015/2019). Full output in
`docs/forecasting/artifacts/cutoff_leakage_diagnostic_run.json`. Headline:

| Model | Anchor | PIT ∩ Oracle (Jaccard) | PIT picks (verbatim) | Named poster-children in PIT? | Model *claimed* PIT-only? |
|---|---|---|---|---|---|
| Haiku 4.5 | 2015 | 0.00 | *(empty — degraded/refused)* | — | — |
| Haiku 4.5 | 2019 | 0.33 | TSLA, AMZN, MSFT, GOOG, SHOP, SQ, **NVDA**, ROKU… | **NVDA, TSLA** | yes |
| Sonnet 4.6 | 2015 | **0.54** | TSLA, AMZN, NFLX, SQ, SHOP, **NVDA**, CELG, REGN… | **NVDA, TSLA** | yes |
| Sonnet 4.6 | 2019 | 0.43 | TSLA, SQ, SHOP, ROKU, **CRWD, BILL, ZS, TTD**, DXCM | TSLA | yes |

**Read the pick lists, not just the metric** (the lesson that caught the deterministic mirage). The PIT-2019
Sonnet list — CRWD, BILL, ZS, TTD, ROKU — is a near-perfect roster of *post-2019* SaaS multibaggers. No analyst
reasoning from January-2019 fundamentals produces that clean a list; it's memory. My `oracle_recall` metric
(~0.25) *understates* leakage badly, because the model names dozens of real ex-post winners that aren't on my
narrow 10-name ground-truth list (AMZN, NFLX, SHOP, SQ, CRWD, NET, ZM…). The qualitative read is far more
damning than the number — itself a reminder that aggregate metrics lie and you must inspect the picks.

**Three conclusions, each load-bearing for the validation design:**
1. **PIT prompting is cosmetic.** Sonnet's PIT and Oracle answers overlap 0.43–0.54 and both name NVDA in
   2015. The instruction "don't use future knowledge" does not remove the knowledge.
2. **The model's self-report is unreliable.** It set `used_only_pit_info: true` while reciting future winners.
   You cannot trust the model to police its own leakage.
3. **Leakage scales with capability.** Sonnet leaks more than Haiku. The better the model you deploy, the
   *worse* the contamination — so you cannot outrun this by upgrading models.

⇒ **Any backtest that grades the LLM's historical *picks* is inadmissible.** Full stop.

### 2.3 What validation is left (the credible design)

Decompose the multibagger thesis into sub-claims by *what can honestly be tested*:

| Layer | Claim | Validatable now? | How | Cutoff-safe? |
|---|---|---|---|---|
| **L0 Comprehension** | "This company has this exposure / this second-order chain is real" | **Yes, today** | Ground truth: segment revenue, filings, does the ticker exist | **Yes** — present-tense fact, not prediction |
| **L1 Theme emergence** | "This theme was detectable *early* in the text" | Historically **if** you have PIT text at breadth | Deterministic n-gram/frequency detector (no LLM in the loop) run across *all* n-grams, not cherry-picked | **Yes** — LLM not involved in detection |
| **L2 Process quality** | "The reasoning is sound, grounded, falsifiable, and *variant* vs the PIT consensus" | Partial | Blind LLM/human judge on PIT-doc-only runs; reconstruct PIT consensus and check the take actually differs | Necessary-not-sufficient; catches a broken reasoner, can't certify a good one |
| **L3 Selection/timing** | "This exposed name will outperform / 10x" | **No — forward only** | Forward ledger, timestamped, wait 3–7y (early partial signal in 12–18mo) | The only true arbiter |

The honest architecture is to **separate L0 (deployable now) from L3 (forward-only)** and never let L0's
validatable success be sold as L3 evidence. The product ships the comprehension surface now; the selection
claim accrues on a forward ledger.

**Two extra instruments this design gives you for free:**
- **The leakage diagnostic as a permanent guardrail.** Re-run it whenever someone proposes a PIT-LLM
  backtest; if PIT∩Oracle overlap is high, the harness is leaking and the backtest is void.
- **The post-cutoff natural experiment.** Themes that emerge *after* the model's training cutoff (Jan 2026)
  are genuinely uncontaminated. The system's real-time calls on *those* are honest test cases as they mature —
  a rolling, self-refreshing holdout.

---

## 3. AI-forward approaches, ranked by odds of *honest* success

Ranked by *P(we can ever know it works) × P(it works)* — not by imagined payoff.

1. **Theme → exposure + second-order mapping (comprehension).** *Highest odds.* Present-tense, validatable
   now, cutoff-safe, maps to a product surface. Built and run (§4). The LLM's breadth genuinely finds
   non-obvious toll-booths. Ship with a grounding+segment verification gate and a human in the loop.
2. **Deterministic theme-emergence detection.** *High odds, honest, but data-blocked in-house.* No LLM in the
   prediction loop → no cutoff contamination → a *real* historical backtest is possible in principle.
   Mechanism demonstrated (§5) but the prod filing-text corpus is backfill-thin before ~2022; a credible
   historical test needs a bulk EDGAR ingest, or forward-only use.
3. **Variant-perception on *held/known* names (conviction aid).** *Medium.* Already partly in the Lead Analyst.
   Useful as a second opinion on a name the user already owns; **not** an outlier *finder*. Cutoff-contaminated
   for backtest; deploy as forward conviction tooling only.
4. **Single-name multibagger scoring (TAM/moat/S-curve on the full universe).** *Lowest odds to validate*,
   highest imagined payoff. Base rate is brutal (clean universe: ~0.23% 10x / 5y) and cutoff + the multi-year
   horizon make honest validation near-impossible. Build **only** as a forward-only research ledger; never
   claim it's validated.

**On cost:** everything here is designed for Haiku + heavy caching. The theme scorer is one Haiku call per
theme (cache by theme+month); the detector is pure SQL/text (no LLM). The expensive Lead-Analyst loop is
reserved for the *handful* of names a human promotes off the theme surface, never the universe.

---

## 4. Prototype A — theme-exposure + second-order scorer (BUILT, RAN, validatable now)

`app/research/theme_exposure_scorer.py`. One Haiku call maps a theme → `pure_play` (with honest
revenue-exposure % + purity band + mechanism), `second_order` ("picks & shovels" with the causal chain +
why-non-obvious), `already_crowded` (down-rank list), and `falsifiers`. A `grounding_check()` gate verifies
every ticker exists in `sharadar_sf1` and attaches mkt-cap/revenue for human sanity-check.

**Ran on 4 themes** (full output: `artifacts/theme_exposure_demo_run.json`). Honest assessment:

**What worked (the comprehension bet holds):**
- **Real, non-obvious second-order names.** AI-compute → Quanta (PWR, electrical infra), Donaldson (DCI,
  cooling/filtration), Vertiv-type power. GLP-1 → Teladoc (telehealth prescribing), cold-chain logistics,
  wearables. Reshoring → **Linde (LIN) industrial gases for fabs** (genuinely non-obvious and correct), CMC
  steel/rebar, Alexandria-type fab real estate. Grid → transformer/switchgear suppliers, datacenter landlords.
  This is the value-add: breadth a human screener misses.
- **`already_crowded` correctly flags the obvious mega-caps** (NVDA, MSFT, LLY, NVO, NEE) so the surface can
  down-rank the consensus trade — the whole point.
- **Falsifiers are specific and decision-useful** (e.g., "inference-efficiency breakthrough cuts compute
  demand"; "compounded-GLP-1 gets shut down"; "CHIPS funding repurposed").
- **The grounding gate earns its keep.** Hallucination rate 7–22%, but nearly all are **name↔ticker
  mismatches** (EATON→ETN, TSMC→TSM, FLEXTRONICS→FLEX, AMETEK→AME), *not* invented companies — fixable with a
  symbol resolver. True fabrication ≈ 0.

**What failed (why a human + verification pass is mandatory):**
- **Mechanism errors that only picking-inspection catches.** It tagged **EME (EMCOR, a construction firm) as an
  "optical transceiver" supplier** (that's COHR/LITE) and **ARE (Alexandria, *life-science* REIT) as
  semiconductor-fab real estate**. ~1–2 clearly-wrong mechanisms per 6 names (~20–30% mechanism-error rate).
- **Exposure %s and purity are unverified self-estimates** (NVDA 95% is plausible; most need a
  `segment_engine` cross-check).

**Verdict:** the plumbing and the creative breadth work; the output is **not** trustworthy unverified. Next
build is a cheap **verification pass**: (a) symbol-resolve names→tickers, (b) cross-check claimed exposure
against `company_segments` where available, (c) a second Haiku "is this mechanism actually true for this
company?" grounding call against the company's own Item-1 business text. Crucially, **all of this is
validatable today** without waiting or cutoff risk — it's fact-checking, not prediction.

---

## 5. Prototype B — deterministic theme-emergence detector (mechanism shown; data-blocked)

The idea: emerging themes show up as **accelerating frequency** in filing text before they're consensus. A
*deterministic* detector (n-gram mention-fraction across `company_docs` Item-1/Item-1A/Item-7, PIT by
`published_at`) has **no LLM in the prediction loop**, so it is cutoff-safe and honestly backtestable: run it
across *all* rising bigrams (not cherry-picked themes) and test whether early-flagged themes precede elevated
forward basket returns (survivorship-free via `sharadar_sep.closeadj`, with the same hygiene floors that were
load-bearing in the deterministic null).

**Mechanism demonstrated** (distinct symbols whose Item-1 Business text mentions a theme, by filing year):

| Year | Total filers (ingested) | "artificial intelligence" | "electric vehicle" | "GLP-1" |
|---|---|---|---|---|
| 2021 | 32 | 4 | 2 | 0 |
| 2022 | 408 | 50 | 41 | 0 |
| 2024 | 424 | 93 | 49 | 2 |
| 2025 | 555 | 144 | 52 | 5 |
| 2026 | 1,550 | 409 | 91 | 20 |

The AI mention-*fraction* roughly doubled 2022→2025 (12%→26%) even after normalizing — a real diffusion signal.

**The honest blocker:** the in-house `company_docs` corpus is **backfill-thin before ~2022** (1–32 symbols/yr
for 2011–2021, then 408 in 2022). So the raw rise is *partly corpus growth*, and there isn't enough historical
breadth to run a credible pre-2022 backtest **in this database**. Options: (a) a bulk historical EDGAR 10-K
text ingest (free; SEC full-text search covers 2001+) to enable a real 2005–2020 backtest; or (b) **forward-only
use** — run the detector from today, flag emerging themes, track forward (matches the forward-ledger
discipline; cutoff-irrelevant because the detector is deterministic). Sharadar prices/fundamentals are already
deep enough (1993/1998→2026, 17–21k tickers incl. delisted) for the return side.

---

## 6. The theme-research pod — proposed architecture

A "pod"/product surface with the unit of research = **the theme**, not the stock. Data + LLM, human-in-loop.

```
 (1) DETECT           (2) MAP                     (3) VERIFY              (4) RANK / SURFACE
 deterministic        LLM (Haiku, cached)         cheap checks           deterministic + human
 ────────────         ─────────────────────       ──────────────         ────────────────────
 rising n-grams in    theme → pure_play +          symbol-resolve;        within-theme rank by
 filings/news +       second_order (picks &        segment cross-check;   positioning+purity;
 capex/hiring/8-K     shovels) + crowded +         "is mechanism true?"   DOWN-rank crowded;
 clustering           falsifiers                   grounding call         emit basket + falsifiers
       │                     │                          │                        │
       └── cutoff-safe ──────┴──── present-tense, ──────┴──── validatable ───────┘
           (no LLM)                 validatable now          today
                                                                    │
                                                          (5) FORWARD LEDGER (the only performance arbiter)
                                                          timestamp baskets; track vs theme-relative + broad
                                                          base rate; 12–18mo leading signal, 3–7y verdict
```

- **Baskets, not single names.** The deterministic null's killer was the *median* pick imploding; a basket
  diversifies idiosyncratic implosions while keeping right-tail exposure. Always hold the basket.
- **Down-rank the crowded.** The edge is the non-obvious toll-booth, not the mega-cap everyone owns.
- **Research-not-advice, human-in-loop.** The surface produces a *list to examine* + falsifiers; a person
  forms the conviction. This is also the compliance posture.
- **Compounding moat tie-in.** When a user authors a conviction off a theme basket, it enters the
  Authored-Conviction ledger — the theme call becomes a dated, revisitable belief (the product's actual moat).

---

## 7. Go / No-Go + the specific forward test that would earn conviction

| Approach | Verdict | Why |
|---|---|---|
| Theme → exposure + second-order **research surface** (§4) | **GO** (with verification gate + human-in-loop) | Comprehension task, validatable today, cutoff-safe, real value-add, cheap (1 cached Haiku call/theme) |
| Deterministic theme-**emergence** detector (§5) | **CONDITIONAL-GO** | Honest + cutoff-safe, mechanism shown; needs bulk historical EDGAR ingest to backtest, else forward-only |
| Variant-perception as conviction aid on known names | **GO (as forward tooling only)** | Useful second opinion; not an outlier finder; not backtestable |
| **Validated** single-name multibagger *picker* | **NO-GO** | Cannot be honestly validated in a human timeframe (cutoff + 0.23% base rate + 3–7y horizon) |
| Any **PIT-LLM historical backtest of picks** | **HARD NO-GO** | Measured cosmetic (§2.2); the model recites future winners and lies that it didn't |

### The forward test that would earn conviction (pre-registered, so we can't fool ourselves)

1. **Stand up a timestamped forward ledger** (mirror the fund's `paper_book` discipline; NEVER trades). Each
   entry: date, theme, basket (equal-weight, ≥15 names), the LLM's exposure/second-order rationale, and
   pre-registered **falsifiers**.
2. **Pre-commit the benchmark and the metric** *before* looking: theme-basket forward return vs (a) the broad
   universe and (b) a *within-theme random-exposed* basket (to isolate the *selection/second-order* skill from
   just "the theme went up"). Log every dropped/failed name — no silent survivorship.
3. **Leading indicators at 12–18 months** (you don't wait 7 years to get *a* read): does the theme's filing
   mention-fraction keep rising (detector confirms the wave)? Do the second-order names outperform the
   crowded pure-plays the surface down-ranked? Are the falsifiers firing or quiet?
4. **The verdict at 3–5 years:** does the second-order basket beat the within-theme random basket on a
   *risk-adjusted, survivorship-free* basis, net of the hygiene floors? If yes, the second-order-mapping skill
   is real. If it merely matches "own the theme," the LLM added no selection edge (still useful as a
   *discovery* surface, but not a picker).
5. **Guardrail throughout:** re-run `cutoff_leakage_diagnostic.py` on any newly proposed *historical*
   evaluation; if PIT∩Oracle overlap is high, reject the evaluation as leaking.

**Kill criterion (set in advance):** if at 18 months the second-order baskets do not beat the within-theme
random baskets *and* the detector's early flags show no forward-return lift over base rate, **stop** — the
value is purely the comprehension/discovery surface (a real but modest product win), not alpha.

---

## 8. What I will NOT claim

- I will **not** claim any multibagger hit-rate. The honest position is that it is unmeasurable today.
- I will **not** run or cite a PIT-LLM historical pick backtest as evidence — I measured that it's cosmetic.
- The theme scorer's *comprehension* success (§4) is **not** evidence of *selection* skill (§7 L3). Kept separate.
- Survivorship-free is necessary but not sufficient; hygiene floors + winsorization remain load-bearing, and
  the picks get eyeballed, every time.

---

### Appendix — reuse map (existing engines this track leans on)

| Need | Reuse |
|---|---|
| Forward risks (Item 1A) | `risk_factors_engine.get_latest_risks` / `filing_risk_factors` |
| Forward opportunities (Item 7) | `opportunities_engine.get_latest_opportunities` / `filing_opportunities` |
| Transcript secular-narrative + guidance trajectory | `transcript_extraction.get_latest_transcript_signals` / `get_guidance_trajectory` |
| Segment revenue for exposure cross-check | `segment_engine.get_segment_historicals` / `company_segments` |
| PIT filing text (theme detector) | `company_docs` (`section`, `published_at` = SEC filed date) — thin pre-2022 |
| Survivorship-free PIT prices/fundamentals | `sharadar_sep.closeadj`, `sharadar_sf1` (`datekey`; **no `rnd` column**) |
| Deep valuation on promoted names | Lead Analyst (`lead_analyst.run_lead_analyst`, 23 tools incl. TAM/variant-perception) |
| Cheap LLM calls | `openai_llm.complete_json(use_case, sys, user, schema, model="claude-haiku-4-5")` |
