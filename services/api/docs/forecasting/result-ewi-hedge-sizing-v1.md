# Result — ewi_hedge:v1 (crisis-EWI-sized tail hedge): INCONCLUSIVE → forward monitor

**Run 2026-08-05** under `prereg-ewi-hedge-sizing-v1.md` (declared before the
run; ONE spec, four fixed variants). Eval: `app/evals/ewi_hedge_sizing.py`.
Harness: VIXM 10% overlay on SPY, 2011-02→2026-07 (185 months), total returns,
15 bps on weight changes. Full JSON: session scratchpad `ewi_hedge_results.json`.

## The declared read

Protection = stress-window return vs no_hedge; bleed = calm-month drag.

| Variant | china_2015 | q4_2018 | covid_2020 | bear_2022 | TOTAL | calm bleed/yr | Sharpe | maxDD |
|---|---|---|---|---|---|---|---|---|
| always_on | +3.3pp | +4.0pp | +8.9pp | +2.2pp | **18.5pp** | 4.6% | 1.04 | −20.2% |
| vix_timed (champion) | −1.2pp | +0.9pp | +8.9pp | −1.3pp | 7.3pp | 1.0% | 1.11 | −24.0% |
| **ewi_sized** | **+1.7pp** | **+2.0pp** | **+4.4pp** | **+2.4pp** | **10.5pp** | **3.1%** | 1.01 | −20.8% |

Declared conditions: (i) positive protection in ≥2/4 windows incl. ≥1 major —
**PASS (4/4, both majors)**; (ii) calm-bleed cut vs always_on ≥30% — **PASS
(33.8%)**; (iii) retain ≥60% of always_on's total protection — **FAIL: 56.9%**.
No REJECT condition trips (>40% retention, bleed improved, 4/4 windows).

**Verdict (as declared): INCONCLUSIVE — forward-monitor only. No wiring, no
seal, no band tuning** (a 0.6×-floor variant would obviously pass (iii) — that
is exactly the post-hoc tuning the prereg forbids; it goes to v2 only as a NEW
declaration if the forward monitor supports it).

## What the pre-declared expectation got right (and what it teaches)

The prereg stated ex ante: the post-GFC negative-gap decade would size COVID
protection DOWN (credit EWIs are structurally blind to exogenous shocks) and
size UP after the 2020-21 credit expansion. Both happened: multiplier 0.5× in
142/187 months (incl. Feb-2020, pressure −0.65), and the 2022 window is the
one place ewi_sized BEAT always_on (+2.4 vs +2.2pp) — the credit-boom-bust
crisis the EWI exists for. COVID alone is 48% of always-on's total protection
in this sample, and halving it is what fails the retention bar.

Also informative: ewi_sized dominates the existing `vix_timed` champion on
TOTAL protection (10.5 vs 7.3pp — vol-momentum whipsawed in china_2015 and
2022) at higher bleed. The two are complementary layers (strategic size ×
tactical timing), but a combined variant was not declared and is NOT run here.

## Forward monitor (the verdict's operative consequence)

`compute_ltdc` now emits `ewi_hedge_multiplier_monitor` (0.5/1.0/1.5 from the
declared bands over the engine's own gap-z/DSR-z) in `ltdc_json` — a labeled
MONITOR field, explicitly not a wired weight. The forward read: accumulate the
monthly multiplier alongside the sealed tail sleeve; revisit as a v2
declaration when forward stress windows accrue (years, not months — declared).

## Honest limits

n=2 major windows; VIXM misses 2008 (the EWI's archetypal case — untestable
with this instrument); the one-sided gap-z history is an expanding-window
approximation; single-country (US) pressure applied to a US-equity hedge.
