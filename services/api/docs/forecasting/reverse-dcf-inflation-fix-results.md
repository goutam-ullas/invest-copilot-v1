# Reverse-DCF implied-growth inflation — fix + validation results

**Status:** three env-gated channels, all default-OFF (byte-identical to the sealed kernel → the R1
forward-ledger seat is untouched). Prod-validated. RESEARCH-not-advice.
**Files:** `app/engines/expectations/expectations_inversion.py`, `app/evals/assumption_formation.py`,
tests `tests/test_expectations_inversion.py`, harness `scripts/ab_reverse_dcf_inflation_fix.py`.
**Artifacts:** `docs/forecasting/artifacts/reverse_dcf_*`, `r2_ab_reverse_dcf_gap_*`.

## The bug
The reverse-DCF (`expectations_inversion` / `build_pit_kernel`) prices per-share value but held share
count fixed, used a pure-Gordon terminal, and a fixed CAPM WACC — so a mature/premium name's whole
valuation premium was forced into revenue growth `g0` → structurally inflated `implied_5y_cagr`
(AAPL 25.1% vs ~8.8% consensus). This inflates the per-symbol baseline + absolute value-gaps (it
caused the R2 assumptions-researcher "systematically bearish" artifact). It does **not** affect
cross-sectional rank, so the R1 seat is unaffected.

## The three channels (each gated, default OFF, composable)
1. **`XE_INVERSION_BUYBACK_ENABLED`** — per-share bridge drifts the float over the horizon from the
   diluted-share series (mirrors `forward_model` terminal-share bridge). Buyback accretion has
   somewhere to go besides `g0`.
2. **`XE_INVERSION_EXIT_MULTIPLE_ENABLED`** — terminal value blends Gordon with a sector/ROIC/growth
   -tiered EV/EBITDA exit multiple (reuses `forward_model._sector_exit_multiple`). A quality name's
   richer terminal attributes to a durable multiple, not implausible growth.
3. **`XE_INVERSION_QUALITY_WACC_ENABLED`** — bond-proxy / betting-against-beta discount-rate
   compression for the mature-defensive residual, gated to mature-quality names and keyed on
   `(1−β)⁺` + a defensive-sector bonus (so growth/cyclical names get zero).

## Prod validation — real solver, all converged (artifacts `reverse_dcf_fix*`)

> **Levels re-derived 2026-07-30 after the restatement-vintage fix** (`_fetch_concept` dedupe,
> memory `measurement-channel-repair-phase1`). The original run predates it, so its *levels* were
> computed on vintage-mixed history. The **deltas — which are the actual finding — reproduce
> within 0.5pp**, and the conclusions below are unchanged. Levels updated in place; the original
> figures are preserved in the `reverse_dcf_fix*` artifacts, which are run records and are not
> edited. New artifact: `artifacts/reverse_dcf_levels_revintaged_2026-07-30.txt` (deterministic
> solver, proxy mode → zero LLM spend; identical across two passes).
>
> Two things to read carefully:
> - **This table's ON column is all *three* channels. Prod serves #1+#2 only** (`XE_INVERSION_`
>   `BUYBACK_ENABLED`/`EXIT_MULTIPLE_ENABLED` set; #3 quality-WACC deliberately unset). #3 is a
>   ~1pp consumer-defensive effect, so for that cohort the user-facing level sits ~1pp *above*
>   this column — e.g. KO reads 20.3 in prod config vs 19.1 all-on.
> - **One earlier claim did not survive.** GOOGL was recorded as non-invertible under OFF, with
>   the exit channel "resolving convergence" as a bonus. On corrected history GOOGL converges
>   under OFF at 39.0% — same code path (`build_pit_kernel`, `apply_fix=False`), reproducible.
>   The non-convergence was a vintage-mixing artifact, not something the fix repaired.

| Cohort | OFF → all-on | Verdict |
|---|---|---|
| Buyback-heavy premium (AAPL 25.1→17.1, META 21.0→12.4, MSFT 26.6→18.3) | −8pp | ✓ principled deflation |
| Calibrated counter-example AMZN 13.1→12.7 | preserved | ✓✓ critical non-regression |
| Hypergrowth NVDA 35.0→23.8 | sane vs 68% trailing | ✓ no over-correction (synthetic fear didn't reproduce) |
| Dilutive names (AVGO/AMZN/ORCL, share_g>0) nudge **up** under buyback | symmetric | ✓ correct sign |
| GOOGL 39.0→16.4 — **converges under OFF** post-vintage-fix | −22.6pp | ⓘ **corrected** (see note above): the "exit channel resolves non-convergence" bonus was a vintage artifact |
| **Mature low-growth premium** KO 22.1→19.1, CSCO 28.3→21.4, TXN 31.5→23.9 | −3–8pp, still 3.5–6.5× realistic (TXN's realistic is *negative*) | ⚠️ **residual not resolved** |

**Fix #3 is real but small on prod data:** prod betas are compressed toward 1.0 (KO shows β=0.95, not
the textbook ~0.6), so the beta leg barely fires — the effect reduces to a ~50bps sector bonus for
consumer-defensive names (KO/PG/PEP/MO ≈ −1pp). It does **not** resolve the KO/CSCO/TXN residual.
Watch: stacking channels pushes already-declining names slightly negative (MO 5.1→−1.3%, arguably
correct since MO revenue is shrinking).

## R2 A/B — does the fix neutralize the researcher "bearish" artifact? (artifacts `r2_ab_*`)
Reprice the DCF at a *realistic* forward growth (researcher base, or trailing proxy) and measure the
value gap vs spot, OFF vs all-on. The bearishness is the inflated bar making realistic numbers look
overvalued.

| Mode | mean value_gap OFF → ON | mean bar_gap OFF → ON |
|---|---|---|
| **Researcher base (LLM, 5 clean names)** | **−50.1% → −16.3%** | −12.1% → **−1.7%** |
| Trailing proxy (14 names) | −33% → −4% (headline; ≈ −46%→−29% excl. the MMM proxy-artifact) | −9.7% → −3.6% |

The artifact is cut by ~2/3. The researcher is **not** actually bearish — it's *bullish* NVDA (base
51%), fair GOOGL (15.7%), mild-rich AAPL (8.8%); the fix corrects the bar so those reads land as
intended (GOOGL value_gap −80%→−22%). **Residual:** KO (−63%) and CSCO (−62%) stay bearish because
their bars stay ~19–22% — same unresolved cohort as the prod validation. (Proxy caveats: trailing
overstates the forward base for growth names (GOOGL/NVDA) and corporate-action distortions (MMM
spinoff → 41%); the researcher mode avoids both and is the higher-fidelity confirmation.)

## Fix #2b — quality/duration exit-multiple premium (the staple-residual v2)
`XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED` (default OFF). Lifts the terminal exit multiple by a
bounded premium (+25% base, +15% for ROIC>0.25, cap +45%) for mature, quality, **defensive-sector**
names only — because a Consumer-Staples name's sector-default 13× EV/EBITDA sits below the ~18-20×
it persistently trades at, so the solver inflates growth to reach the price. Growth / cyclical /
already-generous-multiple (tech) sectors are deliberately excluded, so mature-tech (CSCO/TXN) is not
over-deflated. Prod (artifact `reverse_dcf_fix2b_*`): KO 18.9→17.4, GIS 20.0→10.1, PG/PEP/CL/MNST
deflate ~1-2pp; every non-defensive name (AAPL/AMZN/NVDA/CSCO/TXN) and every gate-excluded name
(KMB high-growth, MDLZ/DUK/SO low-ROIC) is exactly untouched (Δ=0.0).

**But #2b exposes the honest ceiling of this whole line.** It only moves KO ~1.6pp (still 17% vs
~2-4% "realistic"), and it starts OVER-deflating already-fine staples (CL 4.0→1.7%, MO −1.3→−3.5%).
After fixes #1+#2 correct the genuine structural defects, the A/B mean bar_gap is already **−1.7%
(≈zero)** — the *average* name's realistic growth matches its bar. The names still showing a gap
(KO, CSCO) are the ones that genuinely **are** richly valued; forcing their implied bar down to
trailing would erase real "this name is expensive" signal and manufacture false "cheap" reads. So
**#3 and #2b are marginal refinements chasing a partly-legitimate residual** — keep them built and
gated, but do not enable by default without outcome evidence that the residual is error, not signal.

## Enablement — two hard blockers (do NOT flip a global flag)

> **SUPERSEDED 2026-08-02 — BOTH BLOCKERS ARE RESOLVED. Do not act on this section
> as written.**
> 1. The `apply_fix` parameter described below as "recommended, not yet built" **was
>    built**: `expectations_inversion.invert_expectations(..., apply_fix=False)`
>    (`:742`) and `assumption_formation.build_pit_kernel(..., apply_fix=False)`
>    (`:63`). Default `False` → byte-identical to the sealed seat, so read paths opt
>    in per call site and the R1 seat is not contaminated.
> 2. Fixes **#1 (buyback) + #2 (exit multiple) are LIVE on the read path** — see the
>    2026-07-31 journal in `lead-analyst-remediation-plan-v1.md` ("Fixes #1+#2 are
>    LIVE and it persists"). `XE_INVERSION_*` is no longer a no-op.
>
> Index: [`HANDOVER-2026-08-01.md`](HANDOVER-2026-08-01.md) §2 row 6.
1. **Not deployed.** The fix lives on branch `claude/nice-villani-a278d4`; prod runs the pre-fix
   image, which does not read these env vars. `fly secrets set XE_INVERSION_*=1` today is a **no-op**
   (and a gratuitous prod restart). Enabling requires merge-to-main + a backend deploy first.
2. **A global flag would contaminate the sealed R1 seat.** `invert_expectations` / `build_pit_kernel`
   are called by BOTH the user-facing read path (`quant_briefing.py:1605`) AND the sealed
   forward-ledger seat + eval machinery (`forward_ledger.py:185`, `frontier_levers.py`,
   `det_levers.py`, `adversarial_arm.py`, `analyst_seat_v3.py`, `rank_ic_iterate.py`,
   `prior_assembler.py`). The fix is DIFFERENTIAL across names, so it moves the af signal's
   cross-sectional RANK, not just its level — a global env flag would change the sealed seat's
   inputs and invalidate the R1 orth-IC. The whole default-OFF design assumed the flag stays off for
   the seat.
   **Safe enablement mechanism (recommended, not yet built):** thread an explicit `apply_fix` param
   through `invert_expectations` / `build_pit_kernel` — read paths pass it True, the seat/eval call
   sites pin it False (byte-identical even if the env var is set globally). Then set the env flags.

## Verdict + next step

> **SUPERSEDED 2026-08-02 on two points. The fix-#1/#2 verdict itself stands.**
> * **"The residual is a partly-legitimate expensive signal (KO/CSCO/TXN)" was read
>   off ~14 names and does NOT generalise.** On a fresh cross-section (n=84) the
>   mark-down is whole-population and sector-structured: Industrials **−46.3%**,
>   Healthcare −43.8%, Technology −38.4%, against Energy +5.4% and Basic Materials
>   +27.9% (`lead-analyst-remediation-plan-v1.md`, 2026-07-31 journal). A further
>   ~12pp of the ~36pp level bias is a hand-fitted per-sector exit-multiple config
>   with no committed derivation.
> * **"Let the forward ledger adjudicate whether KO's 17% bar is too high" has been
>   partly answered, and the answer is neither.** On 736 anchored cells / 9 anchors
>   the kernel's `value_gap` residualised against QV+momentum is **−0.018**, CI90
>   [−0.080, +0.048] — inside the measured null band, i.e. **no skill in either
>   direction**; its raw −0.079 dissolves under the same residualisation. The raw
>   implied bar's apparent +0.17 is a style exposure (ρ −0.53 to QV, +0.30 to
>   momentum) inflated 2.7× by a 2026-frozen universe.
>   See [`implied-bar-ic-results.md`](implied-bar-ic-results.md).
- **Fixes #1 (buyback) + #2 (exit multiple) are the workhorses** — solid, safe, prod-validated;
  together they neutralise ~2/3 of the researcher "systematically bearish" artifact and leave the
  average name's realistic growth essentially at its market bar (mean bar_gap −1.7%).
- **Fixes #3 (bond-proxy WACC) + #2b (exit premium) are marginal, correctly-targeted refinements**
  (~1-2pp each on the defensive cohort) that chase a residual which is *partly legitimate valuation
  signal* (KO/CSCO genuinely trade rich). They risk over-deflating already-fine staples (CL, MO).
  **Recommendation: keep built + gated OFF; do not enable by default** without forward outcome
  evidence that the residual is model error rather than a real "expensive" signal.
- **Enablement is NOT a flag flip** (see two blockers above). The safe path: (1) thread an
  `apply_fix` param so read paths opt in and the sealed seat pins it off, (2) merge + deploy, (3) set
  the env flags for #1+#2 on the read paths only. Steps 2-3 are a prod-deploy decision (outside this
  branch's scope).
- **Deeper open question:** once #1+#2 correct the structural defects, treat the remaining implied-bar
  premium as *information* (rich-valuation signal), not a bug — the forward ledger, not more DCF
  knobs, should adjudicate whether KO's 17% bar is "too high."
