# Result — the af value-gap signal does not survive sector neutralisation

**2026-08-20 · branch `claude/integration-2026-08-20` · zero LLM spend · offline on the
saved cohort + one read-only prod sector join.**

Not preregistered. This was a confound check run before committing an architecture to the
signal, and it should be read as a strong diagnostic that demands a preregistered
confirmation, not as a settled result.

## Why it was run

`assumption_formation._orth_ic` residualises against QV / QV+mom / QV+mom+LayerA. QV is
computed *within sector*, so residualising against it removes no sector exposure. Sector
never enters the scoring path (`grep sector app/evals/assumption_formation.py` → 5 hits, all
in kernel construction: invertibility, WACC, exit multiple).

Meanwhile the kernel that generates the signal has a **sector-structured** bias
(`xe-premium-attribution-mispricing`): Industrials −46.3%, Healthcare −43.8%, Technology
−38.4% against Energy +5.4%, Basic Materials +27.9%. A sector-structured level bias does not
cancel in a cross-sectional rank — it becomes a sector bet.

## Method

Saved cohort `app/evals/results/af_def_rows.json.gz` (n=734, 108 symbols, 19 monthly anchors
2024-01→2025-07). Sector joined read-only from prod `screen_universe` + `screen_scores`,
108/108 covered. Harness: `services/api/scripts/measure_af_sector_confound.py` — free,
offline, no prod access (the sector map is frozen to
`app/evals/results/af_cohort_sectors.json`), and it reproduces the table below exactly.
`orth_ic` mirrors `assumption_formation._orth_ic` line for line; the
sector-neutral variant additionally demeans **both** the residualised signal and the realised
return within sector, per anchor — i.e. a within-sector IC. Anchor-block bootstrap, 2000
draws, seed 17.

## Result

| signal | control | orth-IC | p5 | p95 | frac>0 |
|---|---|---:|---:|---:|---:|
| `sig_ev_div` (af) | QV only, as built | **0.1061** | 0.0642 | 0.1463 | 1.000 |
| `sig_ev_div` (af) | **QV + sector** | **0.0055** | −0.0532 | 0.0616 | 0.556 |
| `sig_base` (holistic) | QV only, as built | 0.0678 | 0.0015 | 0.1252 | 0.954 |
| `sig_base` (holistic) | **QV + sector** | **0.0674** | −0.0163 | 0.1406 | 0.900 |
| `sig_rand` (control) | QV only, as built | −0.0670 | −0.1204 | −0.0137 | 0.023 |
| `sig_rand` (control) | QV + sector | −0.0553 | −0.1172 | 0.0194 | 0.105 |

**af loses 95% of its measured edge under sector neutralisation and its CI moves to straddle
zero. The holistic read is untouched.**

### The differential is the evidence, not the levels

With ~4.0 names per sector per anchor (median 36 names, 9 sectors), within-sector demeaning is
aggressive and could attenuate mechanically. `sig_base` is the internal control against that:
it receives the identical treatment in the identical frame and is unchanged (0.0678 → 0.0674).
A transformation that merely destroyed signal would have destroyed both.

Demeaning only one side (signal or return) is a mis-specified halfway house — the correlation
between a demeaned x and a raw y is not a within-group correlation — and both signals drop in
those columns (af 0.0144 / 0.0199; base 0.0199 / 0.0333). Those intermediates are recorded for
completeness and should not be read as robustness either way. The valid comparison is
`none` vs `both`.

## Mechanism, and why it was predictable

`ev_div = Σ p_s · (fv_s/spot − 1)` where each `fv_s` comes from `reprice_cagr(kernel, g_s)`.
The kernel is `expectations_inversion`/`build_pit_kernel`, which can place a valuation premium
in exactly one lever — revenue `g0` — because share count is fixed, terminal margin is
regularised to current, and there is no multiple re-rating and no discount-rate channel. Every
Tier-1 and Tier-3 effect is therefore misattributed into Tier-2 growth, and because sectors
differ systematically in duration and capital intensity, the misattribution is sector-shaped.

af is *LLM growth minus that bar, repriced through that same bar*. It inherits the bias.

**The absent discount-rate channel is not only a coverage gap. It is manufacturing a false
alpha signal, and the program built a paper seat on it.**

## Standing and consequences

- The R1 forward seat `assumption_value_gap:v1` (sealed, matures 2027) is **not invalidated**
  — it is a forward track and the forward record still arbitrates. But its prior should now be
  that it is a sector bet, and the seat should carry a sector-neutral companion reading.
- `sig_base` (the holistic read) is now the better-supported Layer-2 candidate, which
  **inverts** the recorded conclusion in `llm-analyst-architecture-process-first` §3, where
  af (0.108) was preferred to base (0.068) on raw orth-IC and the blend beat both.
- Any Layer-2 engine must be gated on a **sector-neutral** IC from here.

## Honest limits

Single cohort, one regime (2024-25), 108 mid-caps, 19 correlated anchors — the same caveats
that applied to the original 0.106. Sector is **current-vintage**, not PIT; sector membership
is stable over an 18-month window so this is a diagnostic, not a PIT claim. The random control
reads −0.055 under sector control and −0.067 without, when pure noise should read 0, so the
**absolute levels in this frame are unreliable in both columns** — this is the unclean outcome
pipeline already recorded in `llm-analyst-architecture-process-first`. Only the differential
between af and base, measured in the same frame against the same control, is being claimed.

Confirmation should be preregistered: PIT sector from `pit_ticker_reference`, a second cohort
outside 2024-25, and a declared bar before the run.
