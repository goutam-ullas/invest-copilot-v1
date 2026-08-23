# Result — Fix D (terminal-margin headroom) fails criterion (b)'s floor

**2026-08-21 · run under `prereg-b41-kernel-repair-criteria-2026-08-20.md` + its universe
amendment · pinned universe `ru:v2/xe_coverable`, sha verified · both keys sabotage-tested
against the channel under test · deterministic, zero LLM spend.**

## The channel

`margin_expansion_headroom` widens — never shifts — the terminal-margin prior SD where a
company has **both** a demonstrated margin trend (`ebitda_margin_latest` above
`ebitda_margin_avg`, measured, not forecast) **and** revenue growth above 3%. Capped at 2.5×.

Widening rather than shifting was deliberate: shifting `mstar_mu` would assert "this company
will expand margins by X pp", which the kernel has no business claiming. The defect is an
over-*tight* prior, so the fix is to loosen it where tightness is unwarranted and let the price
decide. It is also symmetric — margin can move down as easily as up.

It is **not sector-gated** (#2b's failure) and has **no beta leg** (#3's failure). It fires on
**61 of 96** names with complete inputs, including Technology, Healthcare and Industrials —
the population the earlier two channels are structurally gated away from. Reach was not the
problem this time.

## Result

| config | n | total | between | within | between share |
|---|---:|---:|---:|---:|---:|
| baseline #1+#2 | 88 | 117.90 | 16.92 | 100.99 | 14.3% |
| **+ margin headroom** | 88 | 90.70 | **12.87** | **77.83** | **14.2%** |
| Δ | 0 | −27.20 | **−4.05** | **−23.16** | −0.1pp |

*(variances ×10⁻⁴)*

**Between-sector falls 24% — the criterion (b) direction. Within-sector falls 23% — the floor
is breached. The share is unchanged at ~14.2%.**

**VERDICT: FAILS.** The floor exists precisely to catch a channel that lowers the whole bar
rather than the sector-shaped part of it, and that is what this does. An unchanged
between-share is the signature: the distribution is being compressed roughly proportionally,
not re-shaped.

## The pattern across four channels — this is the real finding

| channel | reaches the right population? | effect on between | effect on the ratio |
|---|---|---:|---|
| #2b quality exit premium | no — 3 defensive sectors | rises | — |
| #3 quality WACC | no — beta-gated | rises | — |
| C growth reinvestment | yes | rises (+7.82) | raises the level |
| **D margin headroom** | **yes** | **falls (−4.05)** | **unchanged — lowers the level** |

Fix C raised the implied bar almost everywhere and most where it was highest. Fix D lowers it
almost everywhere. **Neither changes the between/within ratio.** Two channels that do reach the
growth and cyclical population moved the *level* of the bar in opposite directions and left its
*sector structure* essentially intact.

That suggests the sector-shaped misattribution may not be addressable by adding value channels
at all. Every channel so far operates on the level of the implied bar; the sector structure
lives in how that level maps onto sectors — which is a property of the cohort priors and the
sector-keyed branches (`_sector_exit_multiple`, `_sector_not_invertible`, sector cohorts), not
of how much value the kernel can attribute. **Before a fifth channel is written, that
hypothesis should be tested directly**: measure how much of between-sector variance is
attributable to sector-keyed inputs rather than to the value-attribution bottleneck.

Not a claim, a hypothesis — but it is the first thing four failures have in common.

## Two instrument defects found, both mine, both now closed

1. **`set_channels` skipped a missing channel silently.** It guarded with `hasattr` and moved
   on, so measuring a channel absent from the running image returned a clean "no effect" and
   the zero looked like a result. It now raises. The guard was verified to fire against the
   deployed image before this run.
2. **`sabotage()` tested the baseline channels, not the channel under test.** It reported
   "BOTH KEYS CONNECTED" while `margin_headroom` was never switched on. It now takes
   `under_test` and defaults loudly.

A third, upstream: the prod image predates the channel, so the measurement must **shadow-load**
the modified module via `importlib` under its canonical package name — the documented pattern
from the reverse-DCF work. Measuring without it silently scores the old kernel.

## Standing

The channel is committed, **default OFF**, two-key gated, enumerated in `kernel_fingerprint()`,
and covered by the extended `test_apply_fix_default_off_protects_seat`. It is kept rather than
reverted because it is a correct piece of economics with a measured, disqualifying side effect
— the same standing as #2b and #3. It must not be enabled.

Criterion (b) baseline is unchanged: **between 16.92 / within 100.99** on `ru:v2/xe_coverable`.
