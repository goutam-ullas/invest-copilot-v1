# Result — XE claim horizons backfilled; the undated problem is now the Lead Analyst's

**2026-08-22 · workstream 5 · zero LLM spend · prod write applied.**

## Applied

`scripts/backfill_xe_claim_horizon.py --write` against prod.

```
scanned 449   already_had 0   unparseable 0   written 449
```

Verification, read back independently:

| model_version | carries `claim_horizon_days` |
|---|---:|
| `expectations_engine:v1` | **449 / 449 (100%)** |
| `lead_analyst:v1` | 0 / 69 |
| `etf_verdict_*`, `hybrid:v1` | 0 / 5 |
| **total** | **449 / 523 (85.9%)** — was 12.0% |

All 449 carry basis `backfill_constant_2026-07-03`, so a backfilled row stays
distinguishable from one the pipeline writes. Spot-check (GOOGL): `horizon=365`,
`basis=backfill_constant_2026-07-03`, `ref=sector`, and **14 other checklist keys still
present** — nothing clobbered. No view, target or conviction touched.

## The inversion this produces, which is worth stating plainly

`lead_analyst:v1` reads **0/69** on `claim_horizon_days` — and that is correct, not a gap in the
backfill.

The LA carries `time_to_catalyst_days` at 90%. That is a per-name judgement about **when a
catalyst lands**. It is not a scoring window, and the two were deliberately kept as separate
keys so a scorer cannot mistake one for the other.

The LA's *claim* horizon is genuinely undeclared: its targets are undated blends of a 5y DCF,
NTM multiples and 12m street price targets, so there is no period the verdict is evaluated over.

**So the undated-target problem is now precisely where I first placed it — the Lead Analyst —
but for the opposite reason.** My original framing blamed the LA's blending logic and was wrong
about which engine was undated; the measurement moved it to XE; and fixing XE has moved it back
to the LA, this time on evidence rather than assumption. XE's claim was always dated and merely
unrecorded. The LA's is genuinely undated.

## What is unblocked, and what is not

**Unblocked.** The vol-scaled band can now be computed on the live path: XE is the live
per-symbol read and 100% of its rows carry a horizon. `view_band()` will return `vol_scaled`
rather than `fixed_legacy` for those rows once a σ source is wired to the scoring path.

**Not unblocked.** The Lead Analyst's 69 rows still derive `fixed_legacy`, because a band needs
a horizon and its targets do not declare one. That is the remaining item, and it is a design
question about what horizon a blended target refers to — not plumbing.

## Standing

`_HOLD_HIT_BAND`, `_VIEW_BAND_PCT` and `LA_RECONCILE_VERDICT` all unchanged. No verdict has
moved. The only change to live data is three additive keys per XE row.
