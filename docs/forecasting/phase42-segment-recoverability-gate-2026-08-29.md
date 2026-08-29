# Phase 4.2 gate — segment taxonomy repair: FAILS its bar, and the bar was aimed at the wrong problem

**Date:** 2026-08-29 · deterministic, no LLM spend
**Registered bar (§6c):** *"if under ~10 of the 25 non-reconciling names have a
recoverable partition, the absence is permanent and the repair is not worth its
cost."*

## Result: 6 of 25. The bar fails.

Asked the real gate — `decompose_implied_growth` across ru:v2 — rather than
reimplementing it:

| | |
|---|---|
| decomposition OK | **46** (matches the 2026-08-28 artifact exactly) |
| refused: `too_few_segments` | **49** |
| refused: `segments_do_not_reconcile` | **25** |
| refused: `no_revenue_base` | 2 |

Of the 25, **6 are recoverable** by partitioning on the `source` column: AMZN,
DIS, EOG, MSFT, NVDA, VEEV. Under the registered rule, the repair is not worth
its cost.

## But the diagnosis inside it is worth keeping

`company_segments` stacks **complete, independent partitions** in one table,
discriminated by `source`. MSFT FY2025:

```
fmp          9 product lines                      281.7bn   ratio 1.00
fmp_geo      US + Non-US                          281.7bn   ratio 1.00
haiku_item8  Productivity + Cloud + Personal      281.7bn   ratio 1.00
SUM                                              845.1bn   = 3× revenue
```

Every source reconciles perfectly on its own. This is not a mixed taxonomy
needing repair — it is three correct taxonomies summed together, and the fix for
those six names is a `GROUP BY source`, not an extraction project.

**That matters for the bar, and I am flagging it rather than acting on it.** The
"~10" threshold was set assuming the repair meant re-extracting segment data. It
does not. The count still fails as registered, and the decision to spend on six
names — including AMZN, MSFT and NVDA — is a product call, not one to make by
quietly rescoring a threshold after seeing the answer.

## The more useful finding: reconciliation is not the bottleneck

**49 of the 76 refusals are `too_few_segments`, not reconciliation.** Repairing
reconciliation completely would take coverage from 46 to 52 of 122. The segment
coverage problem is mostly that companies do not report enough segments, which
no amount of taxonomy work fixes.

## Four attempts, three of them measuring my own query

Recorded because the failure mode kept regenerating:

1. Summed all sources; re-derived a baseline of 8 reconciling against the
   engine's 46. Measured my query, not the product.
2. Added `fp='FY'` to match the engine. Same bug, same number.
3. Asked the real gate which names it refuses, then reconstructed the revenue
   denominator as `total / ratio` — which gives MSFT 422bn against a true
   281.7bn, so no source matched and it reported **0 recoverable**.
4. Used the denominator verified by hand, with MSFT and AMZN as a built-in
   sanity check: both must come out recoverable or the measurement is still
   wrong. They do. 6 of 25.

Attempts 2 and 3 each produced a confident, wrong number (53 and 0) that would
have been reported as the answer. The check that broke the loop was pinning a
case whose truth I had established by inspection first, and asserting the
measurement reproduces it.
