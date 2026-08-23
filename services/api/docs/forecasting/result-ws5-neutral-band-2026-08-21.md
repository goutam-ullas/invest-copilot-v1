# Result — the NEUTRAL 24% hit rate is a band-width artifact, not a skill reading

**2026-08-21 · workstream 5 (the claim contract) · measured on the 1,659-prediction scored
cohort · deterministic, zero LLM spend.**

## The measurement

`analyst_calibration._HOLD_HIT_BAND = 0.05` scores a NEUTRAL as correct when the name moved
less than 5%, for **every name at every horizon**.

| | absolute 3m | excess 3m |
|---|---:|---:|
| p25 \|move\| | 5.4% | 4.7% |
| **median \|move\|** | **10.6%** | **11.2%** |
| p75 | 22.1% | 20.3% |
| p90 | 32.4% | 33.5% |
| **inside the current ±5%** | **24.0%** | 27.7% |

The recorded "NEUTRAL hits 24%" reproduces exactly — as the fraction of moves that happen to
fall inside a band set at **roughly half** the width a coin-flip NEUTRAL would need (±10.6%).

**It is not a measurement of skill. It is a measurement of the band.**

## The decisive number

Per-name mean |excess 3m move| across 151 names with ≥3 scored predictions:

| p10 | median | p90 | spread |
|---:|---:|---:|---:|
| 2.4% | 11.2% | 34.8% | **14.4×** |

A single constant cannot fit both ends. ±5% is generous for a name that typically moves 2.4%
and near-impossible for one that moves 34.8%.

**So a fixed band makes NEUTRAL a different claim for every name.** An aggregate hit rate over
it mixes skill with volatility and cannot be read as either. That is the defect — not that 5%
is the wrong number, but that *one* number is the wrong shape.

It also explains the finding from the benchmark-relative work that NEUTRAL "barely moved" when
the reference point changed from absolute to excess (24.0% → 24.4%): changing the reference
point cannot fix a width problem.

## What shipped

`app/engines/verdict_band.py` — `band = k · σ(name) · √(horizon_days)`. The same claim for
every name, in the name's own units, so hit rates become comparable across names and horizons.

- `k = 0.8` is **declared, not tuned**: under a normal, E|X| = σ√(2/π) = 0.798σ, so the band
  sits at the name's own median absolute move — a NEUTRAL that is right half the time by
  chance. That is the neutral reference point; a smaller k demands a stronger claim.
- Unknown volatility returns **None**, never a default. An unscoreable prediction is `None`,
  not a miss.
- Floor 2% / cap 60% bound a degenerate σ.
- `describe()` carries a `band_id` and a comparability warning.

Worked example at 3 months: 12% annualised vol → ±4.8%; 35% → ±14.0%; 70% → ±28.0%. The old
fixed 5% sat between the calm and typical cases and nowhere near the volatile one.

9 tests, including that a 6× volatility difference produces a 6× band difference — the property
the 14.4× spread demands.

## The thing that must not be claimed

**Widening a band mechanically raises the NEUTRAL hit rate.** Scoring the same cohort under
`k=0.8` would report a much better number than 24%, and that would be a **re-definition of the
claim, not an improvement in skill.** Hit rates computed under different bands are not
comparable, full stop.

That warning is in the module docstring and in `describe()`'s payload rather than only here,
because it has to travel with the number. A scored row without a `band_id` cannot be compared
to anything.

## Not yet done

Nothing is wired. `analyst_calibration._HOLD_HIT_BAND` and `track_record_engine.NEUTRAL_BAND_*`
still hold the fixed 5%. Cutting over requires a per-name σ source on the scoring path and a
decision about the existing 1,659 scored rows — they were scored under the fixed band and
cannot be silently re-scored under a new one. Both are the next step, and both are decisions
rather than mechanics.
