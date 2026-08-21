# Prereg — G0: confirm the af sector confound under an independent sector taxonomy

**Declared 2026-08-20, before the run. Branch `claude/integration-2026-08-20`.**
Confirms (or refutes) the diagnostic in `result-af-sector-confound-2026-08-20.md`, which was
explicitly **not** preregistered.

## What is being tested

Whether af's measured orthogonal IC collapses under sector neutralisation because it is a
sector bet — as opposed to the collapse being an artifact of the particular sector taxonomy
used, or of the demeaning transformation itself.

## What changes from the pilot, and what deliberately does not

**Changes — the sector source, which is the pilot's weakest link.** The pilot used
current-vintage FMP-style sector from `screen_universe`. This run uses
`pit_ticker_reference.sector`, which is **SIC-derived and independently constructed**. The
taxonomies disagree materially on this cohort — RGLD Basic Materials→Financial Services, COHR
Technology→Healthcare, CLH Industrials→Utilities, DPZ Consumer Cyclical→Industrials. A
confound that survives an independent classification is not a taxonomy artifact.

**Does not change — the cohort.** Still the frozen `af_def_rows.json.gz` (n=734, 108 symbols,
19 monthly anchors 2024-01→2025-07).

**DEFERRED, and why.** The pilot's other stated limit — a cohort outside 2024-25 — is *not*
addressed here. Building one requires running `build_pit_kernel` on new anchors, and another
session is actively repairing that kernel under item B.4.1. A cohort built mid-repair is
uninterpretable: it would carry an unknown mixture of pre- and post-repair channels. This is
deferred until the kernel settles and `kernel_fingerprint()` can stamp which channels were
live. **Declaring it now so it cannot later be presented as an oversight.**

## Primary endpoint

The **paired collapse** for af:

    D_af = orth_IC_raw(sig_ev_div) − orth_IC_sector_neutral(sig_ev_div)

Anchor-block bootstrap, 2000 draws, seed 17, resampling whole anchors. Statistic:
`frac(D_af > 0)`.

**Bar: frac(D_af > 0) ≥ 0.90.** Declared before the run.

## Control endpoint

    D_base = orth_IC_raw(sig_base) − orth_IC_sector_neutral(sig_base)

**Prediction: `frac(D_base > 0)` < 0.90** — the holistic read does not collapse. This is the
control against the alternative explanation that within-sector demeaning mechanically
destroys any signal at ~4 names per sector per anchor. If base collapses as hard as af, the
transformation is the cause and the confound claim fails.

## Discriminating endpoint

    frac( D_af − D_base > 0 )

computed on the same bootstrap draws, so the two are paired rather than compared as
independent estimates. This is the sharpest form of the claim: af collapses *more than* base.

## Power, computed before the bar was fixed

`design_power.assess_bar(bar=0.90, n_periods=19, observed_fraction=…)`:

| assumed effect | implied t | power at n=19 | n for 80% power | verdict |
|---|---:|---:|---:|---|
| pilot af raw separation (frac 0.9995) | 3.29 | **0.978** | 7.9 | ACHIEVABLE |
| weaker (frac 0.95) | 1.64 | 0.642 | 31.7 | NOT ACHIEVABLE |
| marginal (frac 0.90) | 1.28 | 0.500 | 52.1 | NOT ACHIEVABLE |

**The design is achievable only if the paired collapse is large** — comparable to the
separation af showed against zero in the pilot. The pilot's effect (0.1061 → 0.0055, a 95%
collapse) is in that regime, which is why this is run at all.

**Declared consequence, before seeing the result:** if `frac(D_af > 0)` lands **below 0.95**,
the design was underpowered for the true effect and the outcome is recorded as
**UNRESOLVED-UNDERPOWERED**, not as a refutation. A miss at 50–64% power is no evidence of
absence — the lesson from N3 and arm C, both killed at ~30% power and since relabelled.

## Handling declared in advance

- **Singleton sectors.** A sector with fewer than 2 members in an anchor carries no
  within-sector information; demeaning sends both its signal and its return to exactly 0. The
  SIC taxonomy has thin cells on this cohort (Financial Services n=1, Energy n=2, Consumer
  Defensive n=2). Such groups are **dropped from the sector-neutral arm**, and the dropped row
  count is reported. Both arms are then recomputed on the same surviving rows so the paired
  difference is like-for-like.
- **`sig_rand`** is carried as the null control. It does not read 0 in this frame (~−0.06 in
  the pilot), which is why only differentials are claimed, never levels.

## What this does not test

- Whether af has forward alpha. That is the sealed `assumption_value_gap:v1` ledger, maturing
  2027, and nothing here touches it.
- Whether the B.4.1 kernel repair fixes the confound. That is the repair's own gate.
- Whether `sig_base` has alpha. It survives sector neutralisation in the pilot; that is a
  different, un-preregistered question.

## Falsifiers

The confound claim fails if **any** of: `frac(D_af > 0)` < 0.90 at adequate power;
`frac(D_base > 0)` ≥ 0.90 (base collapses too → the transformation is the cause);
or `frac(D_af − D_base > 0)` < 0.90 (the two are indistinguishable).
