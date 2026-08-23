# Result — B.4.1 baseline reproduction, and two things it changes

**2026-08-21 · handover: B.4.1 taken over by the driver-layer session at the user's
direction · deterministic, zero LLM spend · read-only against prod.**

First act after taking over the kernel repair: reproduce the recorded baseline before
changing anything. It did not reproduce, and the reason matters more than the numbers.

## 1. The measurement harness is now committed

`scripts/measure_kernel_sector_dispersion.py`. The recorded baseline (between 17.48e-4,
within 110.54e-4, 13.7% share) came from an ad-hoc harness that was never committed — the
number could be cited but not re-derived, and every later configuration has to be compared
against it on identical machinery or the comparison is not like-for-like. Same gap as the
scratch-path harness in `result-af-sector-confound-*`; closed the same way.

## 2. Hazard 3 fired immediately — on MY harness, not the kernel

The prereg requires sabotage-testing both keys before believing any run. First attempt:

    key1_apply_fix_moves_n_names: 60   connected
    key2_env_flags_move_n_names:   0   INERT
    verdict: A KEY IS INERT — do not trust any measurement

Key 2 was not inert in the kernel. `expectations_inversion` reads its channel flags **once,
at import**, into module-level constants (`:74`, `:93`). Setting `os.environ` afterwards does
nothing, and on prod those vars are already `1`, so "off" and "on" were the same run. Fixed by
patching the module constants; both keys now move 60/60 names.

This is the same defect the previous session hit from the other direction — they passed
`apply_fix` at its default `False` and would have reported "the fixes are inert." **Two
independent sessions, two opposite halves of the same two-key trap, both caught only because
the sabotage test is mandatory.** It should stay mandatory.

## 3. The baseline does NOT reproduce, because the universe was never pinned

| | recorded | this run |
|---|---:|---:|
| n | 94 | 103 |
| between (×10⁻⁴) | 17.48 | **9.21** |
| within (×10⁻⁴) | 110.54 | **82.89** |
| between share | 13.7% | **10.0%** |

The prereg says "94 symbols, 9 sectors, fixes #1+#2" but never says *which* 94. This run took
the first 200 `analyst_rankings` US symbols, of which 103 invert. Different universe, so the
numbers are not comparable and neither is wrong.

**This is a defect in the pre-registration, not in either measurement.** Criterion (b) is a
comparison against a baseline; if the universe is not pinned, the baseline is not reproducible
and the gate is not falsifiable. **Amendment: the universe must be named and frozen before the
repair is written**, alongside the taxonomy that is already a pre-registration item.

## 4. The live fixes already do most of what criterion (b) asks

Measured on one universe, so this comparison *is* like-for-like:

| config | n | total | between | within | between share |
|---|---:|---:|---:|---:|---:|
| all channels off | 97 | 102.22 | **25.38** | 76.84 | 24.8% |
| A base (#1+#2) | 103 | 92.10 | **9.21** | 82.89 | 10.0% |

**Buyback + exit-multiple already cut between-sector variance by 64%** (25.38 → 9.21) and its
share from 24.8% to 10.0%. Within-sector is preserved — it rises slightly, so the fixes are not
flattening the bar.

That right-sizes the remaining work. The prereg warned "do not expect a large headline change"
at a 13.7% share; measured on a pinned universe the residual is **10.0%**, and the channel now
being designed targets that residual, not the original misattribution. It also means the two
live channels are evidence that this class of fix *works* — the earlier failures of #2b, #3 and
fix C were about reaching the wrong population, not about the approach.

## What this does not change

The terminal-margin candidate stands: it is growth-weighted by construction and reaches the
Industrials/Healthcare/Technology population that #2b and #3 are gated away from. The three
closed leads stay closed. Gate (a) stays deferred with its floor. The consensus check stays
rank-only.

## Next

1. Pin and freeze the measurement universe; re-baseline on it (free).
2. Build the terminal-margin channel behind the two-key gate, with
   `test_apply_fix_default_off_protects_seat` extended and `kernel_fingerprint()` enumerating it.
3. Measure against the frozen baseline.
