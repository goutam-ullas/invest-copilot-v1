# Pre-registration — is the implied bar's +0.16 a signal, a style, or a selection artifact?

**Written and committed BEFORE any orthogonalised statistic was computed.** The
commit that adds this file adds the harness (`app/evals/xe_implied_bar_ic.py`)
and nothing else; results land in a later, separate commit. That ordering is the
only thing that makes "pre-declared" checkable rather than asserted.

One statistic was computed before this file, and is disclosed as such: the **raw
IC was reproduced from the committed per-cell artifact** to confirm this study
measures the same quantity the earlier one reported (§1). It is a reproduction of
an already-published number, not a new test, and it is reported either way.

---

## 1. The finding under investigation

`fixc-outcome-arbitration-results.md` §6 recorded that on the PIT outcome panel,
`implied_5y_cagr` was **the only quantity whose interval excluded zero — with the
wrong sign**: ρ ≈ **+0.16**, i.e. a *higher* implied growth bar predicted *higher*
subsequent 365-day returns, 2017–2025.

The expectations-inversion premise is that a high implied bar means the price
embeds demanding expectations ⇒ expensive ⇒ a headwind. The measured sign is the
opposite. If that survives scrutiny it undercuts the workstream's premise.

**Reproduction (computed before this pre-registration, from the committed
artifact `fixc_outcome_panel_cells_2026-08-01.json`, no prod read, no LLM):**

| sample | mean of 9 anchor ρ | published |
|---|---|---|
| paired 498 (fix-C survivors) | **+0.1580** | skill −0.159 ✓ |
| OFF-arm solved 736 | **+0.1663** | — |
| `value_gap`, paired 498 | −0.0200 | skill −0.020 ✓ |

Both published figures reproduce exactly. This study measures the same quantity.

## 2. The three candidate explanations, declared before testing

1. **STYLE EXPOSURE (the boring one, and the prior).** 2017–2025 was a growth-led
   bull market. A high implied bar selects expensive/growth names; growth names
   outperformed. Then +0.16 is a factor loading, not evidence the valuation logic
   is backwards, and the premise survives as a statement about *residual* signal.
2. **THE LOGIC IS BACKWARDS.** The relationship survives residualisation against
   the deterministic factor set. A major result that should change what is built.
3. **SELECTION ARTIFACT.** The panel's 96 symbols are a **2026-frozen mega-cap
   universe back-run to 2017** (`ru:v2` / `mu:v1` lineage, derived 2026-07-30 from
   prod). A name whose 2017 implied bar was high and which then *disappointed*
   fell out of the 2026 large-cap list and was never sampled; one that delivered
   stayed. Conditioning on "still large in 2026" truncates the left tail of
   returns **differentially harder for high-implied-bar names**, which manufactures
   ρ > 0 mechanically. This is distinct from (1) and is not addressed by
   residualising against factors.

Explanation (3) is declared here because it was identified *before* any
orthogonalised number existed, and because the repo has already de-admitted a pod
for a lookahead defect of this family.

## 3. Panel, and what is reused rather than recomputed

`xe_iter_context` via the committed per-cell artifact: **794 rows, 96 symbols, 9
annual anchors** (2017-01-03 … 2025-01-02), `realized_365d` complete on all.
793 rows carry both arms; 1 (`NEE@2021`) has `shared_ok=false`.

* **Signal and outcome are taken verbatim from the committed artifact.** Nothing
  about the kernel is re-run, so this study cannot perturb the quantity it is
  auditing, and every number is re-checkable against a file already on `main`.
* **PRIMARY sample = the 736 cells the deployed kernel (fix C OFF) solves.** That
  is prod's actual coverage. The paired-498 set is reported as a robustness cut
  but is *not* primary: it is selected by which cells fix C happens to break,
  which is irrelevant to this question and induces its own selection.
* Only the **OFF arm** is used. Fix C is OFF in prod and is not at issue here.

## 4. Controls — the repo's own convention, not an invented one

Following `assumption_formation._score` / `_orth_ic` / `combined_backtest`
exactly, and `alpha_phase_a._qv_raw` / `_pit_momentum` for construction:

* **QV** = `0.5·z(val) + 0.5·z(qual)` within anchor, where `val`/`qual` are the
  mean of `factor_library._value_composite` / `_quality_composite` computed from
  the latest `sharadar_sf1` row with `dimension='ART'` and **`datekey <= anchor`**.
* **MOM** = PIT 12-1 momentum, `closeadj` from (anchor−365d) to (anchor−21d),
  `sharadar_sep`, prices strictly before the anchor.
* Missing control → 0 after z-scoring (the repo convention), coverage reported.

Residualisation is per anchor via OLS with intercept (`_resid_multi`), then the
statistic is the **pooled Spearman** of the residual against `realized_365d` —
which is what `_orth_ic` does. The mean-of-anchor-ρ form used by the fix-C study
is reported alongside so the two studies are comparable.

Control ladder, declared now:

| id | controls |
|---|---|
| C0 | none (raw IC) |
| C1 | QV |
| **C2** | **QV + momentum — the PRIMARY** |
| C3 | QV + momentum + log market cap + sector demean (over-control diagnostic) |

## 5. Statistics

* **Null floor, measured on THESE cells** — `assumption_formation._rand_for`, the
  deterministic-hash control, scored through the identical pipeline. The repo's
  recorded floor is **−0.067** on a *different* (2024–25, 19-anchor) cohort; a
  floor is panel-specific, so it is re-measured here and the recorded value is
  quoted for context only.
* **Effective n = 9 anchor cohorts, not 736 rows.** ~82 names share each anchor's
  single 365-day market window. Any interval assuming 736 independent rows is
  wrong. Uncertainty is reported three ways, all pre-declared:
  1. anchor-block bootstrap, cohorts kept whole, **10,000 draws, seed 20260801**
     (matching the fix-C study) — the primary interval;
  2. symbol-cluster bootstrap, same settings — the other dependence axis;
  3. exact two-sided sign test on the 9 anchor ICs. With n=9 the smallest
     attainable two-sided p is 0.0039 and 8-of-9 gives 0.039 — stated up front so
     a null is not later read as a refutation.
* **Regime split** — per-anchor IC, raw and orthogonalised. Declared in advance:
  positive in **≥8/9** anchors ⇒ "uniform"; positive in **≤6/9**, or with the sign
  concentrated in the growth-led years (2020–21, 2023–24) ⇒ "regime-dependent",
  which is a style reading.

## 6. Test T7 — the survivorship probe for explanation (3)

`implied_5y_cagr` cannot be computed for delisted names (the kernel needs
`company_facts`, which only covers the product's universe). So the probe uses a
**transparent stand-in for the implied bar that IS computable survivorship-free**:

> **`bar_proxy`** = within-anchor mean of `z(ps) + z(pe) + z(evebitda)` from
> `sharadar_sf1` ART, `datekey <= anchor`. Higher = the price embeds more relative
> to current fundamentals. Crude and deliberately so.

`sharadar_sf1` is survivorship-free: of 13,760 tickers with data at 2017-01-03,
**10,483 have none after 2024-01-01**.

Measured two ways at the same 9 anchors, same 365d forward horizon (`sharadar_sep`
`closeadj`, no forward filter of any kind):

* **(a)** on the panel's 96 symbols — establishes whether the proxy tracks the
  real thing;
* **(b)** on a **survivorship-free anchor-time universe**: the top-N US names by
  `marketcap` **as of that anchor**, selected with no knowledge after the anchor,
  including every name that later died.

**Faithfulness gate, declared now:** T7 is only informative if the proxy tracks
the quantity it stands in for. Require **median per-anchor Spearman between
`bar_proxy` and `implied_5y_cagr` ≥ 0.30** on the panel. Below that, T7 is
reported as uninformative and carries no weight in the verdict.

## 7. Decision rule — fixed now

Primary quantity: **orth-IC of `implied_5y_cagr` against C2 (QV + momentum),
pooled Spearman, on the 736 OFF-solved cells.**

* **(a) STYLE EXPOSURE** — orth-IC point estimate **< +0.08** (roughly half the raw
  value, and inside the measured-null band) **AND** its 90% anchor-bootstrap CI
  **includes 0**. ⇒ the premise survives; the finding is a caveat about the RAW bar.
* **(b) THE LOGIC IS BACKWARDS** — orth-IC **≥ +0.11** (≥ ⅔ of raw) **AND** the 90%
  anchor-bootstrap CI **excludes 0** **AND** ≥7/9 anchors positive. ⇒ major result.
* **(d) SELECTION ARTIFACT** — if T7 passes its faithfulness gate and shows
  `bar_proxy` IC clearly positive on the panel but **≤ 0** on the survivorship-free
  universe, then the correct reading is (d) **regardless of T2**, and neither (a)
  nor (b) is supported.
* **(c) UNRESOLVED** — anything else, including a point estimate between the
  thresholds, or any CI wide enough to contain both hypotheses.

**Declared explicitly: a positive point estimate whose CI straddles 0 is NOT
evidence for (b).** At effective n=9 (c) is a likely outcome and is a full,
reportable result, not a failure.

## 8. The contrast that matters most for the product

The same ladder is run on **`value_gap`** (the kernel's actual output: implied vs
fair value, in price units) and on `demand_gap`.

Declared in advance: **the raw bar being a growth proxy would be unsurprising and
mostly harmless — the serious result would be the GAP being backwards.** The
earlier study found `value_gap` skill straddling zero in both directions, so the
contrast between bar and gap is the informative comparison, not either alone.

## 9. Pre-declared threats to validity

* **Common-mode non-PIT elements inherited from the panel.** `_compute_wacc` reads
  the current ERP/macro panel/beta and is not anchor-aware; cohort base rates are
  fitted on full history. These inflate the *level* of any absolute IC here and
  are inherited, not introduced. Stated, not hidden.
* **Price-source mismatch.** `realized_365d` comes from the panel's own
  `market_price_daily`/feature-cache path; the controls use `sharadar_sep`. The
  controls are controls, not the outcome, so this is a second-order concern — but
  it is recorded.
* **Control coverage < 100%** is expected (2026 constituents lacking 2017 SF1
  rows). Missing → 0 post-z, per repo convention; coverage reported per anchor.
* **Multiplicity.** One primary quantity (C2 orth-IC of `implied_5y_cagr`), one
  control ladder, one contrast signal, one survivorship probe, three uncertainty
  treatments — all fixed here. The verdict rests on the primary plus the T7 override.
* **The 736 sample is itself conditioned on invertibility.** Names the kernel
  cannot invert are absent from both this study and prod, so this matches
  deployment — but it is not a random sample of equities.

## 10. What this cannot settle

A style-exposure or unresolved verdict does **not** establish that the inversion
premise is correct — only that this panel does not refute it. Nine cohorts of a
96-name mega-cap universe cannot license a general claim about valuation signals,
in either direction. Zero LLM spend; prod is read-only; no flag is enabled and no
kernel default is changed.
