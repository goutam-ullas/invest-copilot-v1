# Result — macro-pattern-mining-v1: 576 tests → 1 graduated pattern (+9 pre-flagged trivial mechanics), 22 verify casualties

**Run 2026-08-06** under `prereg-macro-pattern-mining-v1.md` (declared and
committed BEFORE any correlation was computed; commit `29ae2836`). Harness:
`app/evals/macro_pattern_mining.py` (8 tests green, incl. an end-to-end
planted-signal graduation and a PIT-exclusion test). Data: the scratch SQLite
mirror of the prod macro spine (copied to the session scratchpad; zero prod
access, zero LLM, zero network; seed 20260806 throughout). Full per-test
ledger: `artifacts/macro-pattern-mining-v1-final.json`.

## The space, as declared and as realized

| | |
|---|---|
| Enumerated family | **576** (B: 188, C: 188, D: 200) |
| Computed | **576** (0 NOT_COMPUTABLE — every test met the declared floors) |
| BH-FDR q=0.05 realized threshold | p ≤ **0.0025** (z_eff 3.02; Bonferroni reference α=8.7e-5) |
| Train survivors (FDR + effect floor) | **32** (B: 8, C: 18, D: 6) |
| Verify outcomes | **1 GRADUATED**, 9 GRADUATED_SELF_AR (pre-flagged trivial), 2 VERIFY_FAIL_V1, 20 VERIFY_FAIL_BOTH |
| Expected false graduations under the null | 32 × ~0.0025 ≈ **0.08** |

Achieved train MDEs (median per class, from the realized BH threshold and
bootstrap SEs) vs the prereg's planning ranges — all landed inside:

| Class | Achieved MDE (median) | Prereg planning range |
|---|---|---|
| B h=1m | 0.096 | 0.075–0.13 |
| B h=3m | 0.147 | 0.13–0.22 |
| C (3m) | 0.119 | 0.14–0.24 |
| D (1y) | 0.273 | 0.17–0.28 |

Class A (US time-series → cross-asset) and all 12m horizons were excluded ex
ante on the declared power computation and were not searched.

## The one graduated discovery

### `D|jst:cpi_yoy|level_z|l0 → next-year real bond return` — NEGATIVE

A country's inflation rate relative to its own expanding history (level z)
negatively predicts its next-calendar-year **real** government bond return,
cross-country (JST, 18 countries, 1870–2020, wars excluded).

| Partition | mean IC | 95% CI | p | n ICs |
|---|---|---|---|---|
| Train (half-A countries × ≤1945) | **−0.278** | [−0.41, −0.15] | 0.00025 (two-sided) | 41 |
| V1 (half-A × 1946–2020) | **−0.130** | [−0.234, −0.020] | 0.0095 (one-sided) | 71 |
| V2 (held-out countries × 1946–2020) | **−0.091** | [−0.169, −0.014] | 0.0097 (one-sided) | 71 |

Screens (declared §9): NOT redundant with momentum (residual IC −0.154, p=0.00025)
or carry/short-rate (−0.145, p=0.00025). Stale +1y placebo: −0.069, p=0.009 —
attenuated ~55% but nonzero, i.e. a slow state variable, not a news reaction.

**Post-hoc decomposition (labeled post-hoc, full sample, all countries):**

| Read | mean IC | p |
|---|---|---|
| → REAL bond return | −0.150 | 0.0003 |
| → NOMINAL bond return | −0.053 | 0.12 (n.s.) |
| → next-year inflation | **+0.244** | 0.0003 |
| → REAL equity return | −0.044 | 0.12 (n.s.) |

So the mechanism is transparent: **inflation is persistent (+0.24), and
nominal bond returns do not compensate — high-inflation-vs-own-history
countries go on to deliver eroded real bond returns.** The nominal leg was
itself predictable pre-1946 (train IC −0.143, p=0.0025) but is dead in the
modern era (V1 −0.030 / V2 −0.005, n.s.) — post-war bond markets price the
nominal side; the real-return erosion survives because the inflation
persistence itself is what nominal yields under-adjust to. Decade profile:
the effect is strongest in inflation-unstable eras (1920s–30s −0.30,
1940s–50s −0.23, 2000s–2010s −0.16) and ~zero in the disinflation-stable
1980s–90s (−0.01). The pattern is bond-specific — the equity read is null.

Caveats carried per the prereg: JST is a modern reconstruction (non-PIT,
discovery-grade); returns are local-currency real, not an investable USD
object; CC BY-NC-SA — internal use only.

**What this can legitimately inform:** (a) a **covariate/risk-state for rate
exposure** — an inflation-vs-own-history z is a defensible sizing state for
sovereign-bond books (it is the LEVEL cousin of the banked
`macro_revision:v1` inflation-revision sleeve, and it is consistent with
`multistrat_mvf_mo`'s M3 sustained-inflation vol uplift); (b) a candidate
cross-country RELATIVE bond tilt — **only if** per-country sovereign-bond
instruments ever enter the tradable universe (they are not in it today);
(c) nothing on the equity side. Forward monitoring is declared in
`prereg-macro-pattern-forward-v1.md`; **nothing is wired.**

## The 9 GRADUATED_SELF_AR (pre-flagged trivial, quantified for the record)

Two known mechanics, now measured at deflated significance on this panel:

1. **CPI mean-reversion, 3m** (7 variants: level_z/pctile/xz/chg × lags of
   `bis:cpi_yoy` → Δcpi_3m, ICs −0.09 to −0.19): inflation high vs its own
   history or vs peers → falls over the next quarter. Persistence/reversion
   of the series itself — flagged self-AR ex ante, not a discovery.
2. **Policy-rate cycle continuation** (`policy_rate|accel` l0/l3 →
   Δpolicy_3m, ICs +0.10 train → **+0.26/+0.40 verify**): central banks that
   are accelerating rate changes keep moving in that direction. Textbook
   gradualism; the verify-era strength (2013+, dominated by the 2015-18 and
   2021-23 cycles) is striking and useful **state-engine context** (rate-cycle
   continuation is forecastable), but it is a macro-outcome claim, not a
   return claim.

## Verify casualties (all 22, equal prominence)

Train-significant (p ≤ 0.0025, past the effect floor), then dead or flipped
out of sample:

| Pattern (train IC) | Verify | Reading |
|---|---|---|
| `B\|tc_private_pgdp\|level_z/pctile` × lags × h1/h3 (6 tests, −0.07…−0.12) | V1 & V2 ≈ 0.00 | **The credit-level wall, now at IC granularity**: private-credit/GDP levels carried cross-country equity information pre-2013 and exactly none after. Mirrors the `country_cycle:v1` H1/H2 sign-flip. |
| `B\|gprc\|level_z/pctile\|l3\|h1` (2 tests, −0.08) | V1 & V2 ≈ 0.00, wrong-signed | Geopolitical-risk levels: in-sample artifact. |
| `C\|weo:rev_gdp\|rev_z → Δpolicy_3m` (−0.260) | V1 +0.06, **V2 +0.25 SIGN-FLIPPED** | Regime artifact: 2008–17 train = ZLB/easing era; 2018+ contains a hiking cycle where the growth-revision→policy mapping inverts. A warning against wiring revision→policy reaction functions fitted on one monetary regime. |
| `C\|policy_rate` level/xz → Δpolicy (4 tests) | dead | Rate-level reversion to the era mean — regime-bound, gone OOS. |
| `C\|credit_gap/dsr/tc_private accel-chg` → macro outcomes (3 tests) | dead | Weak train effects, nothing OOS. |
| `D\|credit_gdp\|chg → equity` (−0.244) | V1 +0.05, V2 +0.01 | Credit growth → next-year equity: pre-war only. |
| `D\|cpi_yoy\|chg/pctile/xz → real bond` (3 tests, −0.20…−0.24) | V1 −0.06…−0.08 (p 0.07–0.16), V2 ≈ 0 | The CHANGE/percentile formulations of the graduate die; only the own-history LEVEL z survives both axes. |
| `D\|equity_tr_real_1y\|xz → real bond` (−0.219) | V1 +0.02; V2 −0.10 (p=0.013, passes alone) | Cross-asset momentum-ish read fails held-out time on train countries. |

Notable near-misses that did NOT clear the BH threshold (reported for
transparency; NOT promotable, NOT re-testable without a new prereg):
`D|jst:credit_gdp|level_z → equity` −0.221 (p=0.0045), `D|jst:term_spread|chg|l1
→ equity` +0.144 (p=0.0035), `B|credit_gap|level_z|l0|h1` −0.059 (p=0.0035).

Everything else — **544 of 576 tests — is NULL at the declared bar.** That
includes every WEO-revision → cross-country equity test (the multi-region
extension of the revision sleeve found no cross-sectional analog at monthly
granularity), every GPR lag-0 test, all DSR → return tests, and all Class B
h=1m tests except the credit-level train-era artifacts.

## Structural lessons (the paid-for knowledge)

1. **Published macro LEVELS carry no out-of-sample cross-country equity
   information at monthly granularity** — now established at the individual
   series×transform level (188 Class B tests), not just at the composite-book
   level (`country_cycle:v1`). The train-era credit-level ICs evaporating
   post-2013 is the sharpest single illustration of the discounting wall in
   the program's ledger.
2. **The one thing that survives 150 years and both held-out axes is an
   inflation-erosion effect on real bond returns** — a risk-state fact, not a
   trading signal: it is exactly the kind of slow, mechanism-transparent
   relationship the state-engine/covariate architecture was built to hold.
3. **Reaction-function patterns are regime-bound**: the revision→policy sign
   flip across the ZLB/hiking boundary is a concrete instance of the
   fitted-regime-conditioning failure mode the house has now hit four times.
4. Honest multiplicity + two-axis verification did their job: 32 plausible
   train survivors (many with p=0.0003) reduced to 1 mechanism-transparent
   graduate; a naive single-split scan would have "discovered" two dozen.

## Determinism & artifacts

Seed 20260806, n_boot 4000, numpy-only. Artifacts committed alongside:
`artifacts/macro-pattern-mining-v1-final.json` (full 576-row ledger with all
train/verify statistics and screens) and
`artifacts/macro-pattern-mining-v1-train.json` (train checkpoint).
Scratch inputs: session-scratchpad copy of `phase0_smoke.db`. No governed
table was written; no book, allocator, or sealed track was touched.
