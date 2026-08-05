# Pre-registration — ewi_hedge:v1 (crisis-EWI-sized tail hedge)

**Declared 2026-08-05, BEFORE the eval was run.** Companion result doc:
`result-ewi-hedge-sizing-v1.md`. Eval: `app/evals/ewi_hedge_sizing.py`.

## Thesis and role

Dalio-engine Phase 3, book #3 (book #1 country_cycle:v1 was REJECTED — states
don't price relative returns). The surviving fund route for the slow crisis
EWIs (Phase 2: credit-gap/DSR AUC 0.62, 1.5-5y leads) is the **HEDGE role**,
where `pod_admission_routed` v2 applies **no standalone-Sharpe bar** — the
question is protection-per-bleed, stress-window coverage, and convexity. The
state SIZES insurance; it never times entries.

## Power/honesty (computed FIRST)

VIXM exists 2011+ → 15 years, **four declared stress windows, only n=2 majors
(COVID, 2022)**. Nothing here is statistically establishable; this is a
window-level descriptive comparison feeding a forward monitor. The 2008 window
— the EWI's archetypal use-case — is NOT covered by the instrument; declared
as a known gap, not an excuse usable later.

**Honest ex-ante expectation (declared so hindsight can't rewrite it):** the
one-sided US credit gap spent 2011-2019 depressed (the post-GFC decade), so the
EWI will have sized protection DOWN into COVID (an exogenous shock the credit
EWI is structurally blind to) and UP after the 2020-21 credit expansion into
2022. The verdict rules below are written to score exactly that trade-off.

## Declared spec (ONE spec)

- **Signal — US LTDC pressure** at month-end t (from `macro_country_series`,
  published_at ≤ t): mean of
  (a) z of the one-sided Hamilton projection gap (h=8q, lags=4) on US
      tc_private_pgdp, z vs the gap's own expanding history (min 20 obs);
  (b) z of US dsr_private vs its own expanding history (min 20 obs).
  Either component alone if the other is unavailable; no signal → 1.0×.
- **Weight bands** (declared): pressure < −0.5 → **0.5×**; −0.5..+0.5 →
  **1.0×**; > +0.5 → **1.5×**, applied to the always-on VIXM overlay at the
  harness's 10% base allocation (i.e., effective 5%/10%/15%).
- **Variants compared** (all four fixed; nothing added later):
  `no_hedge` (SPY), `always_on` (VIXM 10%), `vix_timed` (the existing
  tailhedge_pod VIX-momentum champion, reference), `ewi_sized` (this book).
- **Harness**: monthly, SPY + VIXM total returns, tailhedge_pod cost/alloc
  conventions (15 bps on weight CHANGES).
- **Stress windows** (declared): 2015-08..2016-02, 2018-10..2018-12,
  2020-02..2020-04, 2022-01..2022-12. Majors = the last two. Calm months =
  everything else.

## Declared metrics

Per variant: overlay-vs-SPY return delta per stress window (protection),
annualized drag in calm months (bleed), full-period maxDD and Sharpe of the
overlaid portfolio.

## Verdict rules (declared)

- **CANDIDATE-ADMIT (hedge)** if `ewi_sized` (i) delivers positive protection
  in ≥2 of 4 stress windows including ≥1 major, AND (ii) cuts calm-period
  bleed vs `always_on` by ≥30%, AND (iii) retains ≥60% of `always_on`'s total
  4-window protection.
- **REJECT** if it delivers positive protection in <2 windows, or worsens
  calm-period bleed, or retains <40% of total protection.
- Between → **INCONCLUSIVE — forward-monitor only** (sized state published
  monthly alongside the sealed sleeve; no wiring).
No band edits, no window edits, no variant additions after this declaration.
