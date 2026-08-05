# Pre-registration — macro probability claims track (v1)

**Declared 2026-08-05, BEFORE the first claim was sealed.** Engine:
`app/engines/macro_prob_claims.py`; table `macro_prob_claims` (migration 0244).

## What this track is (and is not)

Dalio-engine Phase 5.3: the engine's forward-scored probabilistic layer — the
validation clock that runs at feasible speed (annual outcomes resolve every
year; cycle-timing's clock needs ~150 years). This is a **CALIBRATION
monitor, not an alpha claim**: it tests whether the engine's stated
uncertainty is honest (the exact failure Dalio's published ranges exhibited:
0/20 coverage), and whether consensus-plus-calibrated-bands carries skill over
an unconditional baseline. Nothing here gates, sizes, or trades anything.

## Declared claim family (ONE family in v1)

Monthly, at the current anchor only (same governance as the cycle state):
for each eligible (region, subject), a probabilistic forecast of the
**NEXT full calendar year's** outcome:

- Subjects: `gdp_growth` (WEO NGDP_RPCH definition), `cpi_inflation`
  (PCPIPCH period-average definition).
- Eligible regions: those with BOTH a WEO discounted path and a computable
  realized outcome in the spine — cpi: the WEO panel regions with BIS
  `cpi_yoy`; gdp: regions with `gdp_real` mirrors (us/jp/gb at declaration).
- **Center** = the latest WEO vintage's next-year value (consensus, not our
  view — v1 scores the honest-consensus construction; an engine-tilted
  competitor would be a SEPARATE declaration).
- **Distribution** = center + the POOLED cross-region surprise-quantile
  offsets for that subject from `macro_surprises.surprise_panel` (2009 →
  latest complete year, ALL years including COVID — no convenient exclusions),
  at declared quantile levels {5, 10, 25, 50, 75, 90, 95}%. Minimum panel
  n = 30 per subject, else no claim.
- Write-once: content-hashed rows, ON CONFLICT DO NOTHING; a claim never
  changes after sealing.

## Declared scoring (at resolution)

A claim resolves when its target year completes and the realized outcome is
computable from the spine (`macro_surprises.realized_annual`; realized values
inherit the spine's data-revision caveat, documented). Per resolved claim:
1. **CRPS** via the standard quantile-decomposition approximation: mean over
   the 7 declared levels of 2×pinball loss.
2. **CRPS_climatology**: same scoring against the unconditional pooled
   quantiles of realized outcomes for that subject (the no-information
   baseline).
3. **coverage_hit_80**: whether realized fell inside the declared 10-90 band.

## Declared readout rules

- First readout at **≥40 resolved claims per subject**; interim numbers are
  monitoring only.
- Calibration PASS: empirical 80%-band coverage within **[70%, 90%]**.
- Skill is DESCRIPTIVE: mean CRPS skill = 1 − CRPS/CRPS_climatology reported
  with a cross-region-correlation caveat (one global shock hits many regions —
  effective independence is far below claim count; no significance claim will
  be made from pooled counts).
- Failure handling: coverage outside the band → the offsets are recalibrated
  in a NEW model_version (v2) and both versions keep accruing; v1 rows are
  never edited.

## What cannot change after this declaration

Claim family, quantile levels, pooling rule, minimum n, center construction,
scoring formulas, the 40-claim readout floor, and the [70,90] acceptance band.
