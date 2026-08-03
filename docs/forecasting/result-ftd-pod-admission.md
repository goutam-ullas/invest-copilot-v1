# Result: `ftd_pod` NOT ADMITTED — and the code's own gate would have admitted it

*2026-08-03 · resolves `prereg-ftd-pod-admission-v1.md` · one run, one verdict*

## 1. Verdict

| registered criterion | value | |
|---|---|---|
| corr to combined book ≤ 0.30 | −0.034 | ✓ |
| full-period net Sharpe > 0.20 | 0.43 | ✓ |
| **H1 Sharpe > 0.20** | 0.997 | ✓ |
| **H2 Sharpe > 0.20** | **−0.063** | **✗** |
| tradability guard active | excludes 15.0% | ✓ |
| edge not only the untradable short leg | long leg positive | ✓ |
| PIT survives a wider skip | 0.43 → 0.61 at lag 6 | ✓ |

**NOT ADMITTED.** No sealed track, no capital. Per the pre-registration: recorded as measured, with
no re-derivation of the threshold, no alternative lookback, no subgroup.

## 2. The implemented gate said ADMIT

`ftd_pod.backtest` returned `"admit": true`. Its flag is:

```python
admit = corr_book <= 0.30 and trad_sh > 0.20      # both halves never checked
```

Both conditions hold (−0.034 and 0.43). So **the code would have admitted a pod whose second half is
negative.** `stats()` computes H1 and H2; the flag simply never reads them, while the registration
requires Sharpe > 0.20 in BOTH OOS halves.

This is the third guard in this one pod found weaker than its own description:

| documented as | actually |
|---|---|
| FTD qty / average daily **share** volume | shares ÷ **dollars** — ~half a price factor (ρ = −0.54) |
| tradability guard, "mandatory ... how LOWVOL was rejected" | excluded **0.0000%** of names — inert |
| admission needs Sharpe > 0.20 in both OOS halves | flag checks only the full-period Sharpe |

The docstrings describe a rigorous pod the code never was. Documentation is not a control.

## 3. The hypothesis is refuted in its stated DIRECTION

The registration: *"HIGH FTD intensity → NEGATIVE forward returns ... edge expected in the SHORT leg."*

| leg | Sharpe | H1 | H2 |
|---|---|---|---|
| long (LOW intensity) | **+1.067** | 1.396 | 0.890 |
| short (HIGH intensity) | **−0.898** | −0.923 | −0.911 |

Shorting high-FTD names **loses money, consistently, in both halves**. High-intensity names went up.
Everything that works is the long leg — low-FTD names outperforming — which was never the claim and
has no stated mechanism behind it.

So this is not "a good idea that missed a bar". The directional prediction is wrong, and the
surviving effect is an unhypothesised long-side one that would need its own registration, its own
mechanism, and its own `n_trials` charge before it meant anything. It is not pursued here.

## 4. What the corrected guard revealed

| book | Sharpe | H1 | H2 |
|---|---|---|---|
| tradable (Reg-SHO tail excluded, 15%) | 0.43 | 0.997 | −0.063 |
| including the untradable tail | 0.803 | 1.484 | 0.333 |

**Nearly half the apparent edge lives in the 15% of names Reg SHO flags as persistently failing** —
i.e. exactly the hard-to-borrow names you cannot actually short. That is the mirage the guard exists
to catch, and it caught it the first time it was capable of firing. On the old inert setting the two
rows would have been identical.

## 5. PIT is clean

Widening the publish-lag skip does not kill the signal (0.43 → 0.493 → 0.429 → 0.61 at lags 2/3/4/6).
Whatever is in the long leg is not an artifact of the SEC's ~T+20-35 day dissemination lag. That is
worth recording because it is the failure mode that killed `options_flow`.

## 6. Status

`ftd_pod` stays **out**. The registered hypothesis is refuted; the pod fails the registered gate on
H2; and the surviving long-side effect is a different, unregistered claim.

Kept from this work, independent of the verdict:
* the dimensional fix (correct regardless of performance),
* `EXTREME_INTENSITY = 0.0227`, derived from Reg SHO rather than chosen,
* `scripts/run_ftd_admission_gate.py`, which applies the REGISTERED criterion — the next pod through
  this gate will be judged on both halves.

Reproduce: `python scripts/run_ftd_admission_gate.py`
