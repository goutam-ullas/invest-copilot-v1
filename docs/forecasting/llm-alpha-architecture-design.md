# LLM-Alpha Architecture Design — candidate architectures + cutoff-matched testing plan

*2026-07-17. Written after the deterministic program closed and the V4 memorization result. This is the design
spec for the next phase: find an LLM-analyst ARCHITECTURE that produces real alpha, validated leakage-free.*

---

## 0. What we are testing, and the founder's framing (locked)

We are testing **architectures, not models.** Backtest each candidate architecture with the cheapest *cutoff-
matched* model that is valid for the anchor (no outcome leakage). If an architecture's *shape* survives
leakage-free backtesting, **then** forward-ledger it live with a frontier model and accumulate a real forward
record. The backtest answers "is this shape capable of alpha at all"; the forward ledger answers "does today's
best model realize it." Decoupling these is the whole point — it lets us use weak-but-old models to validate
shape cheaply.

---

## 1. The failure taxonomy (what the design MUST respect)

Everything below was measured this session, leakage-audited, anchor-block-significant unless noted.

| # | Finding | Design consequence |
|---|---|---|
| 1 | Deterministic public factors (momentum, value, demand, regime, value-chain) are **dead or textbook** — zero FF-alpha | Do NOT build another deterministic factor. The LLM's *judgment* is the only untested lever. |
| 2 | LLM **absolute valuation** (V4) is ~2/3 memorization; leakage-free it is weak at 180d, **anti-predictive at 365d**, and **does not beat Street** (p≈0.8) | Absolute valuation of well-known names is the WRONG unit. It anchors to memorized price levels. |
| 3 | **IC is not alpha.** Momentum IC 0.045 = 0 alpha (it IS the MOM factor) | Score on **vs-Street (same cells)** and **vs-factors**, never raw IC. |
| 4 | **Anchors (time), not names, bind power.** Every prior MDE was 2.6–4.3× too optimistic | Maximize valid ANCHORS. Cutoff ladder is how. Judge with anchor-block CIs. |
| 5 | Mega-caps are the **worst** place for LLM edge — efficient, over-covered, most-memorized | Test where the market is INefficient: under-covered names, relative judgments. |
| 6 | Survivorship bias ≈ 0 (measured) | Survivor universe is acceptable when fundamentals are needed. |

**Design principles derived:** (a) seek inefficiency (under-covered, not mega-cap); (b) de-anchor from price
(relative/comparative, price-blind); (c) use the LLM for what it uniquely scales (reading *all* the filings/
transcripts for many thin-coverage names, synthesizing change); (d) beat STREET on cutoff-matched cells as the
product gate, beat FACTORS as the alpha gate.

---

## 2. Part 1 — Model → cutoff → maximum testable anchors

Rule: a model is valid at anchor A iff its knowledge cutoff C is **≥ ~3 months before A** (margin for
pre-release leakage). Backtest window also requires the horizon to be **resolved by today (2026-07)** — a 365d
horizon needs A ≤ 2025-07.

**Cutoff estimates** (public, to be treated as approximate; all available on OpenRouter, pricing per 1M tok):

| model (OpenRouter id) | ~knowledge cutoff | in/out $/M | notes |
|---|---|---|---|
| `openai/gpt-3.5-turbo` | Sep 2021 | 0.50 / 1.50 | weak analyst, but unlocks 2022 anchors |
| `openai/gpt-4-turbo` | ~Apr 2023 | 10 / 30 | capable; unlocks mid-2023 |
| `anthropic/claude-3-haiku` | ~Aug 2023 | 0.25 / 1.25 | cheap, capable |
| `meta-llama/llama-3.1-70b-instruct` | ~Dec 2023 | 0.40 / 0.40 | cheap, capable |
| `openai/gpt-4o` (2024-08-06) | ~Oct 2023 | 2.50 / 10 | the current valid V4 seat |
| `openai/gpt-4o-mini` | ~Oct 2023 | **0.15 / 0.60** | cheapest capable — the workhorse |
| `qwen/qwen-2.5-72b-instruct` | ~2024 | 0.36 / 0.40 | cheap; cutoff uncertain |
| `anthropic/claude-3.5-sonnet` | ~Apr 2024 | (via OR) | strongest sub-2024-mid |

**Maximum valid quarterly anchors, fixed-model (365d resolved, cutoff-matched):**

| model | first valid anchor | valid quarterly anchors to 2025-07 | monthly |
|---|---|---|---|
| gpt-4o / gpt-4o-mini / llama-3.1 (cutoff ~Oct–Dec 2023) | 2024-01 | **7** (2024-01…2025-07) | ~19 |
| gpt-4-turbo (~Apr 2023) | 2023-07 | ~9 | ~26 |
| gpt-3.5-turbo (Sep 2021) | 2022-01 | ~15 | ~43 |

**The trade-off, stated plainly:** older cutoff → more anchors, but weaker analyst → conflates "architecture
fails" with "model too weak." Two testing modes:
- **Mode A (clean, recommended first): fix one capable cheap cutoff-matched model** (`gpt-4o-mini`, cutoff
  ~Oct 2023) over its 19 monthly valid anchors 2024-01…2025-07. Architecture comparison is clean; ~19 anchors
  is real power at anchor-block level.
- **Mode B (deep, later): the cutoff ladder** — per anchor, the newest model with cutoff < A. Extends to 2022,
  at the cost of model-heterogeneity across time (acceptable because each anchor's cross-section is scored
  independently and the architecture is what's held constant).

**Cost:** gpt-4o-mini at ~$0.02/cell. A 50-name × 19-anchor architecture backtest ≈ 950 cells ≈ **$20–30**. We
can test **all** candidate architectures for the price of the single Opus run we avoided.

---

## 3. Part 2 — The architecture (corrected 2026-07-17 after the founder's three-part test)

**The correction:** the first menu asked the LLM to "give me the answer" (rank by forward return) — the V4
mistake repeated. The right design asks the LLM only JUDGMENT questions, uses our PROVEN deterministic models
for the return math, and leverages the DEEP PIPELINES we already have. And the objective decomposes into two
levels — *which sectors, and which names within sectors, are underpriced vs where they're likely to be at
90/180/365/500d* — where we have already solved the sector level in production.

### #1 (LEAD) — Two-level expectations-gap  *(the corrected primary architecture)*

**Objective, decomposed:**
- **Sector level → SOLVED.** Layer A (cross-sector macro-factor tilt) is our one proven, robust, live edge —
  it IS "which sectors are underpriced." We have never combined it with the within-sector work; we must.
- **Name-within-sector level → the expectations gap.** Not a return guess — a mispricing read:

```
price ──►[reverse-DCF + implied growth from PE/PEG/EV-EBITDA]──► implied_expectations   (DETERMINISTIC, no LLM,
                                                                    │                     no memorization)
deep pipelines (transcripts, filings, ──► LLM: JUDGMENT ONLY (0-100, │
 segments, earnings beat/miss track,       never a price/return):    │
 forensic) ──────────────────────────►   guidance_credibility,       ▼
                                          demand_corroboration,   realistic_expectations
                                          moat_trajectory,             │
                                          accounting_flag_realness,    │
                                          method_disagreement_reason   │
                                                mispricing = realistic − implied  ◄──────┘
                                                              │
                              forecast(h) = Layer A sector tilt ⊕ mispricing,  h ∈ {90,180,365,500}
```

**Where valuation methods fit (the founder's question):** they are the TRANSLATION LAYER between price and
expectations, and they earn their keep run in REVERSE.
- **Reverse-DCF** = primary expectations extractor ("what growth/margin path does this price imply?"). Live in
  the Expectations Engine (`forward_models`).
- **PE / PEG / EV-EBITDA** = fast, robust implied-growth proxies; PEG in particular frames the judgment
  ("cheap-on-growth — is that consensus growth too optimistic [trap] or too conservative [edge]?").
- **Method DISAGREEMENT** (DCF-cheap vs PEG-expensive) = a value-trap flag AND a specific LLM judgment surface.
- **Forward DCF / analyst price targets** = the PRODUCT/conviction layer, NOT the alpha signal. Measured this
  session: our value composite (PE/EV-EBITDA-based) IS the HML factor → **zero FF-alpha as a raw signal.** So
  valuation is alpha ONLY as reverse expectations-extraction + judgment surface, never as forward fair-value.

**Why it's memorization-resistant AND beats Street:** the LLM never sets a DCF assumption or outputs a price —
it judges whether the MARKET'S OWN implied path is believable ("is this guidance credible given a 2024 filing"
has no future-price label). Street gives a target number; we give a calibrated read on whether the price's
implied expectations are too high or too low — using pipelines that let one LLM read all the filings for
thousands of thin-coverage names, which no sell-side desk scales.

**Why it satisfies the three-part test:** (a) LLM answers judgment questions, not the return; (b) leverages
Layer A + reverse-DCF + valuation scorecard + forensic (our proven deterministic models); (c) leverages
`company_docs` + transcripts + `company_segments` + `earnings_actuals` + FRED demand map (our deep pipelines).

**Build (staged):** (i) deterministic `implied_expectations` per (name, anchor, horizon) from reverse-DCF +
multiples — zero-LLM, testable now; (ii) 3–5 judgment features extracted cutoff-matched (gpt-4o-mini) on the
valid window; (iii) deterministic combiner (leakage-free, held-out anchors) → mispricing; (iv) ⊕ Layer A →
forecast; (v) score vs Street + FF-alpha (§4). Start with the 2–3 highest-mechanism judgment features
(guidance_credibility using `earnings_actuals` track record; demand_corroboration using transcript vs FRED
driver; accounting_flag_realness using forensic vs filing text).

**Gating dependency:** PIT pipeline coverage on the 2024–2025 valid window (§below). If thin, a small backfill
precedes (ii).

### Supporting candidates (components / fallbacks, scored the same way)

### A. Comparative, price-blind, within-sector ranking  *(BUILT: `v4_comparative_ranking.py`)*
**Unit:** a sector peer-set at an anchor. **Ask:** "rank these peers by forward total return," PRICE-BLIND (no
spot, no Street target, no market cap), justified by relative operating/competitive differences. One call ranks
the whole sector; its output IS the within-sector signal.
**Mechanism / why it could work:** de-anchors from memorized price levels (attacks failure #2 directly);
extracts the relative judgment we actually want instead of as a noisy by-product of N absolute valuations.
**Status:** coded, dry-runnable; needs the **cutoff-matched multi-anchor run**. **This is the gating experiment**
— the cleanest test of "does the LLM have ANY relative skill beyond factors." If A fails cutoff-matched, B–F are
mostly not worth building.
**Data:** peer sets from the held universe (have). **Cost:** ~$20 (gpt-4o-mini, 19 anchors).

### D. Change / event extraction  *(not valuation)*
**Unit:** one name at an anchor. **Ask:** read the LATEST 10-Q/10-K/8-K/transcript available at the anchor and
extract the *material DELTA vs the prior filing* as a directional forward signal (guidance change, margin
inflection, competitive commentary, demand-language shift) — NOT a valuation.
**Mechanism:** alpha from information-synthesis SPEED (a PEAD/drift the LLM reads directly), the thing a human
analyst does at the moment of change. Least memorization-prone family — the signal is "what does this specific
new text say," not "what is this famous stock worth."
**Data:** PIT filing/transcript text at anchor (`company_docs`, transcript tables — verify PIT coverage).
**Cost:** ~$30 (longer prompts). Rank: **2nd** — most mechanistically distinct from everything that failed.

### B. Under-covered universe
**Unit:** same as A or the valuation pipeline, but on **small/mid-caps with low sell-side coverage** (few
`sell_side_ratings`), where Street IC is weak and mispricing is likelier.
**Mechanism:** alpha lives where coverage is thin. An LLM that reads the actual filings for a name 2 analysts
cover can beat that thin consensus in a way it never can for AAPL. Directly attacks failure #5.
**Data:** need fundamentals + filings for small-caps (availability is the risk — verify before building).
**Rank: 3rd.**

### C. Street-disagreement / variant-perception bet
**Unit:** one name. **Signal:** act ONLY where |LLM_view − Street| exceeds a threshold; bet on the LLM's
direction. **Score:** conditional on material disagreement, does the LLM's direction predict realized > Street?
**Mechanism:** consensus is usually right (efficient); alpha is the tail where it's wrong AND the LLM correctly
sees why. Tests the "variant perception" thesis head-on.
**Caveat:** the schema-v2 pilot found the LLM is an upside-conservative *echo* of Street — this tests whether the
*disagreements* carry signal or are just noise. **Rank: 4th.**

### E. LLM-as-judgment-feature-factory
**Unit:** one name → a vector of 0–100 scores on HARD-TO-QUANTIFY judgments the LLM is actually good at
(management-execution trajectory, competitive-moat change, guidance credibility, capital-allocation quality).
A **deterministic** model then combines those features + the known factors.
**Mechanism:** separate the LLM's genuine skill (reading qualitative signal) from its weak skill (price
forecasting); the deterministic layer is a firewall against memorization leaking into the final number (the
LLM never sees or outputs a price/return).
**Data:** feature prompts + a small held-out training set for the combiner. **Rank: 5th** (most build, but the
cleanest anti-memorization design).

### F. Cutoff-matched model ensemble
**Unit:** N cheap cutoff-matched models rank the same names; use cross-model **agreement** as a confidence
filter (bet only where models concur) or **disagreement** as a signal.
**Mechanism:** diverse-model consensus denoises. Cheap (all cheap models). **Rank: 6th** — likely a denoiser on
top of A, not a standalone edge; run only if A shows life.

---

## 4. Pre-registered scoring (identical for every candidate — non-negotiable)

1. **Leakage-free:** cutoff-matched model per anchor (§2). No exceptions.
2. **Universe:** NOT the 30 mega-caps for the headline test (efficient/over-covered). Use a broader / under-
   covered set; report mega-cap subset separately.
3. **Metrics, in order of what they mean:**
   - **vs STREET on identical cells** (the product gate) — paired diff, **anchor-block CI must exclude 0**.
   - **vs MOMENTUM / vs FF5+MOM alpha** (the alpha gate) — does it carry info beyond factors.
   - within-sector IC + decile, anchor-block CIs, reported but never concluded-from alone.
4. **Power honesty:** print `n_anchors`, anchor-block CI, and `min_detectable_effect`. With ~19 monthly anchors
   the MDE is ~0.02–0.03; effects below that are inconclusive, not null.
5. **Gate to proceed to forward-ledger:** an architecture must **beat Street, anchor-block-significant, on
   cutoff-matched cells, at 180d or 365d.** That is the bar. Nothing has cleared it yet.

---

## 4b. Pipeline coverage — is #1 buildable NOW? (measured 2026-07-17)

Coverage in the 2024–2025 valid window (the gpt-4o-mini cutoff-matched anchors):

| substrate | role | coverage | verdict |
|---|---|---|---|
| `company_facts` (XBRL) | reverse-DCF + multiples inputs | 2,172 names | ✅ broad |
| `consensus_estimates` | fwd EPS/rev for PE/PEG | 558 names | ✅ good |
| `company_docs` (10-K/10-Q text, timestamped) | LLM reads PIT filings | **1,925 names** | ✅ broad, PIT-clean |
| `earnings_actuals` (beat/miss, surprise, timestamped) | guidance_credibility feature | 239 names | ✅ covers test univ |
| `forensic_signals` | accounting_flag_realness | 321 names | ✅ ok |
| `filing_risk_factors` / `filing_opportunities` | moat / competitive judgment | 1,093 / 723 | ✅ ok |
| `sell_side_ratings` (Street PIT) | the vs-Street baseline | 256 names | ⚠️ the binding constraint |
| `company_segments` | demand_corroboration feature | 200 names | ⚠️ thin (that ONE feature) |
| `forward_models` (reverse-DCF cache) | pre-computed implied exp. | 134 names | compute on-demand instead |

**TEST UNIVERSE = 229 names** (Street-PIT ∩ filings ∩ fundamentals, 2024–2025). Real cross-section.
**Verdict: BUILDABLE NOW, no backfill for the core.** The two thin pieces (`company_segments`, the reverse-DCF
cache) affect only the `demand_corroboration` feature and a cache we can compute on demand from `company_facts`.
PIT discipline is clean: extract judgment features *fresh at each anchor* from timestamped `company_docs` +
`earnings_actuals` (pre-extracted tables like `filing_risk_factors` hold latest-only and are the PROD cache, not
the backtest substrate — the backtest reads PIT text directly).

**Cost recheck:** gpt-4o-mini input is $0.15/M, so a judgment-extraction call reading a ~30k-token filing +
emitting 5 scores ≈ **$0.005/name-anchor**. Full monthly backtest (229 × 19) ≈ **$22**; a 3-quarterly-anchor
pilot (229 × 3) ≈ **$3.50**. Cheap holds even with rich prompts.

---

## 5. Recommended sequence

1. **Build #1's deterministic spine first (zero-LLM, testable immediately):** `implied_expectations` per
   (name, anchor, 90/180/365/500d) from reverse-DCF + PE/PEG/EV-EBITDA on the 229-name universe. Sanity: does
   the raw expectations-gap (implied vs a naive realistic prior) even correlate with realized? This gates the
   LLM spend — if the deterministic spine is inert, judgment features can't rescue it.
2. **#1 pilot (~$3.50):** 2–3 highest-mechanism judgment features (guidance_credibility from `earnings_actuals`;
   accounting_flag_realness from `forensic_signals` + filing text; moat_trajectory from risk/opportunity text)
   via gpt-4o-mini, cutoff-matched, 229 names × 3 quarterly anchors. Combine deterministically. Score vs Street
   + FF-alpha (§4).
3. **Gate:** if the pilot beats Street directionally → expand to 19 monthly anchors (~$22) for the powered
   verdict, then forward-ledger with a frontier model. If flat/negative → the expectations-gap-via-judgment
   thesis is likely dead; fall back to candidate A (the cheap built ranking) as a final check, then write up.

*(Legacy sequence, superseded by the above: A cutoff-matched first. A remains the cheap fallback in step 3.)*
3. Winners (if any) → **forward-ledger with a frontier model** and accumulate a real out-of-sample record; that
   record, not another backtest, becomes the product claim.

**Honest prior:** after the V4 memorization result, my expectation is that A comes back flat-to-weak — the same
pattern as everything else. But A is cheap, leakage-free, already built, and it is the one test that could
legitimately reopen the alpha question. It is worth the $20 in a way the $162 Opus run never was.
