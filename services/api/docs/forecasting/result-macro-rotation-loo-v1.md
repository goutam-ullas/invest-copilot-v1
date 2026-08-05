# Result — macro_rotation leave-one-out risk reduction (v1): bar NOT met

**Measured 2026-08-05 on prod (read-only, Fly app machine).** Closes the
pod-admission audit's flagged gap: `macro_rotation` sat in
`POD_ADMISSION_EVIDENCE` as a diversifier with
`leave_one_out_risk_reduction=None` — "the missing measurement, not the
calendar, is the blocker."

## Declared protocol (stated before the run, in the measurement script)

Allocator = the production `meanvar_floored` scheme (qv floor 0.60, 36m
trailing mean/var, min 18 obs, median stand-in), mirrored locally over
once-loaded pod series (the CPU-throttled-worker lesson). Primary metric =
**annualized vol of monthly book net returns**; secondary = maxDD. Sample =
common months of the 10-pod deterministic spec, 2013-01+, walk-forward
(142 book months). LOO = (risk_without − risk_with) / risk_without.

## Measured

| | ann vol | maxDD | ann ret |
|---|---|---|---|
| WITH macro_rotation | 3.31% | −12.11% | −0.22% |
| WITHOUT | 3.29% | −11.92% | −0.17% |

**LOO vol reduction = −0.006** (bar: ≥ +0.05) · LOO maxDD reduction = −0.016.

Rotation-pod stress record (own series): GFC 2008-09..2009-03 **0.0** (held
flat by its crisis guard — by design), COVID 2020-02..04 **+4.4%**, 2022
**+19.6%**.

## Verdict

The diversifier bar **fails on a measured number** rather than on absence of
evidence. Mechanism: at production floored-MV weights the pod's trailing
edge-per-risk is ~0, so the allocator assigns it near-zero capital — a pod
holding ~0% of the book cannot reduce book risk by 5%. The gate stays closed
honestly; the roster's structural-core handling is unchanged. Any future
promotion needs either a materially better rotation signal (a new declaration)
or a role reassessment — not a re-measurement of the same thing.

Caveat: the common-sample window (2013+, bounded by the newest pods) excludes
the GFC, where the rotation pod's crisis-flat guard is most valuable; the
declared metric doesn't credit that. Recorded, not re-litigated.
