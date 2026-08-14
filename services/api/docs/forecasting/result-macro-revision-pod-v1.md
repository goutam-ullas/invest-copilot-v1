# Result — macro_revision:v1: LOCAL CANDIDATE READ, MASTER-PLAN RESEARCH ONLY

**Master-plan remediation, 2026-08-05:** `CANDIDATE-ADMIT` below records the
original local preregistration verdict only. It is not Stage 7 admission. The
sleeve remains a standalone forward research track at zero deployable weight,
pending role definition, exact implementation evidence, independent review,
and owner acceptance. Historical DBnomics editions now use their indexed-at
availability dates, with conservative month-end fallback when metadata is absent.

**Run 2026-08-06** under `prereg-macro-revision-pod-v1.md` (declared first; ONE
spec, integer bias map, no decay parameters). Eval:
`app/evals/macro_revision_pod.py`. Sample: 2012-05 → 2026-08 (**172 months, 68
vintage events** — the min-6-prior-revisions rule delays the first signal to
~2012, so the declared GFC-tail window predates the sample; reported as null).

## The declared reads

| Metric | Primary | R1 stale-vintage placebo |
|---|---|---|
| Net annual return | **+3.48%** | −0.57% |
| Net Sharpe (descriptive; MDE 0.66) | 0.455 | −0.068 |
| Halves (ann.) | **H1 +1.3% / H2 +5.6% — same sign** | — |
| Max drawdown | −19.9% | — |
| Corr to SPY | −0.21 | — |
| COVID window | +1.8% | — |
| 2022 bear | **+21.7%** | — |
| Corr to combined book (prod, 142 common months) | **0.076** | — |

**Verdict per the declared rules: CANDIDATE-ADMIT (diversifier).** All four
conditions pass: net > 0 ✓, halves same-sign ✓, **the placebo collapses to ~0
(−0.6%/yr vs +3.5%)** — the load-bearing check: reacting to the CURRENT
vintage's revision is what pays, so the mechanism is news-reaction, not a slow
artifact ✓, corr-to-book 0.076 ≤ 0.30 ✓.

The 2022 result is the economic signature: inflation-up/growth-down revisions
→ long GLD/DBC, short TLT/SPY through the one post-2012 window where the
consensus path moved hardest. This is what the country_cycle:v1 reject
predicted should work instead of levels — and the first supportive evidence
that it does.

## Flags recorded with equal prominence

1. **Tail-decile corr = 0.50** (delta +0.42 vs the full-roster fair-weather
   bar of 0.20): in the combined book's worst decile the sleeve co-moves more.
   Its crisis-WINDOW returns are positive (2022 +21.7%, COVID +1.8%), so the
   delta may reflect shared inflation-regime months where BOTH moved (in the
   sleeve's favor) — but the full `pod_admission_routed` diversifier admission
   must clear this bar with a proper conditional-mean read, plus the
   turnover/cost/liquidity/implementation evidence pack. NOT attempted here.
2. Sharpe 0.455 < MDE 0.66 → **not statistically established**; descriptive.
3. H2-concentration: most of the return sits post-2019 — one great
   inflation-revision cycle carries the result (68 nominal events ≈ ~34 per
   subject; far fewer independent macro episodes).
4. Single-region signal (US) on US assets; multi-region extension would be a
   NEW declaration.

## Standing

`persist_revision_book` seals the sleeve as its **own standalone forward
track** (`macro_revision:v1` / `macro_revision`, 30d horizon) — wired into
`pod_persisters`, NOT into any multistrat roster. The forward ledger
arbitrates; full roster admission is a separate future declaration gated on
the fair-weather read and the operational evidence pack.
