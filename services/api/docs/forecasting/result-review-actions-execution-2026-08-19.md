# Execution of the quant-stack review actions

*2026-08-19 · branch `claude/execute-review-actions` · zero LLM spend · read-only against prod Neon
except one additive `factor_pod_series` rebuild under a NEW version id*

Eight actions came out of the consolidated review. Executing them produced three results that
matter more than the actions themselves, so those are first.

---

## 1. The headline: the equity leg's alpha is an exact null, and the book is now one leg

`ff_alpha.run_books()` existed and was documented as "the F1 deliverable" but **had never been
run**. Run now, over every sealed book, bypassing the admission gate:

| book | n | alpha %/yr | t | hml | rmw | mom | mkt | R² |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **qv_factor** | 258 | **0.29** | **0.30** | −0.090 | 0.244 | −0.007 | −0.017 | 0.229 |
| macro_rotation | 311 | 0.23 | 0.21 | 0.007 | −0.072 | 0.136 | 0.018 | 0.149 |
| futures_trend | 244 | 0.66 | 0.88 | −0.032 | −0.047 | 0.077 | 0.034 | 0.144 |
| carry_curve | 287 | 5.71 | 2.68 | −0.026 | 0.126 | 0.054 | −0.118 | 0.093 |
| long_vol_tail_mt | 185 | 11.01 | 2.21 | −0.783 | −0.084 | −0.165 | −0.849 | 0.418 |
| country_rotation | 322 | −0.48 | −0.46 | 0.002 | −0.003 | 0.095 | 0.062 | 0.133 |
| cot_positioning | 244 | 1.85 | 1.58 | 0.042 | −0.023 | −0.037 | 0.013 | 0.028 |
| credit_carry | 286 | 0.97 | 1.08 | −0.069 | −0.026 | −0.074 | 0.019 | 0.088 |
| fx_carry | 532 | 1.33 | 1.20 | 0.048 | −0.014 | −0.005 | 0.159 | 0.109 |
| merger_arb | 308 | 7.53 | 1.20 | 0.584 | 0.170 | −0.036 | 0.440 | 0.101 |
| _combined_equal_capital | 184 | 2.56 | 2.52 | 0.001 | 0.057 | 0.029 | −0.025 | 0.074 |

**`qv_factor` alpha = 0.29%/yr at t = 0.30.** Independently recomputed with `numpy.linalg.lstsq`
outside the module: alpha 0.289%, t 0.302, R² 0.2294 — matching to four decimals. The
`RuntimeWarning: divide by zero encountered in matmul` emitted during the run is therefore
**cosmetic**; verified rather than assumed, because a trivial all-ones matmul on this machine does
**not** warn, so the recorded "spurious Apple Accelerate warnings" gotcha did not apply and could
not be used to wave it away.

Read the non-equity rows as orthogonality checks, not alpha, as the module instructs.
`long_vol_tail_mt`'s 11.01% at mkt −0.849 is a convex payoff mis-fit by a linear regression, not
skill. `merger_arb` at hml 0.584 / mkt 0.440 is carrying real equity beta.

### The pod family no longer clears its own gate

The admission gate has been rebuilt since the memos: role-routed (alpha / diversifier / hedge),
with tail-conditional correlation, named crisis-stress coverage, leave-one-out risk reduction,
deflated Sharpe at `n_trials=22`, and **fail-closed on missing evidence**. Re-running it:

| pod | role | verdict |
|---|---|---|
| carry_curve | alpha | FAIL `deflated_sharpe` (0.471 vs 0.95) |
| credit_carry | alpha | FAIL `deflated_sharpe` (0.527) |
| fx_carry | alpha | FAIL `not_fair_weather`, `deflated_sharpe` (0.817) |
| merger_arb | alpha | FAIL `deflated_sharpe` (0.870), `no_crisis_worse_than_limit` |
| macro_rotation | diversifier | FAIL `leave_one_out_risk_reduction` (−0.006 vs +0.05) |
| futures_trend / country_rotation / cot_positioning | diversifier | INCOMPLETE → fail closed |
| long_vol_tail_mt | hedge | INCOMPLETE → fail closed |

**0 of 9 admitted. `qv_factor` is the only surviving sleeve.**

Taken together: the book is one leg, and that leg's alpha is statistically indistinguishable from
zero. That is a coherent and defensible thing to be — a carefully engineered, honestly costed
factor replication — but it is a different claim from the one the older memos imply.

---

## 2. A live defect: `qv_factor:v2` was never carried through the restatement

The 2026-07-31 restatement correctly wrote its corrected series under **new version ids** rather
than overwriting (write-once discipline). Measured across every stored version:

| series | Sharpe | alpha %/yr | t | stage |
|---|---:|---:|---:|---|
| `qv_factor:v1` | 1.694 | 8.27 | 7.92 | pre-remediation |
| `qv_factor:v1r2` | 0.908 | 4.98 | 4.20 | +F2/F3/universe |
| `qv_factor:v1r3_b00` | 0.615 | 2.64 | 2.69 | +HTB excluded, zero fee |
| `qv_factor:v1r3_b05` | 0.487 | 1.91 | 1.96 | +borrow 0.5× |
| `qv_factor:v1r3_b10` | 0.358 | 1.19 | 1.22 | +borrow 1.0× (base) |
| `qv_factor:v1r3_b20` | 0.100 | −0.25 | −0.26 | +borrow 2.0× |
| `qv_factor:v1r4_ftd` | 0.283 | 0.64 | 0.65 | +observed shortability |
| **`qv_factor:v5_f9f12`** | **0.158** | **0.29** | **0.30** | **+F9 costs +F12 value denominators** |
| `qv_factor:v2` | 1.731 | 9.33 | 8.30 | **pre-remediation** |
| `qv_factor:v2r2` | 0.984 | 5.92 | 4.81 | +F2/F3/universe |

Every row of the published restatement ladder reproduces to ~0.001 on Sharpe. The correction chain
is sound and independently verifiable.

**The defect:** `QV_SERIES_VERSION` is an env-overridable indirection defaulting to the fully
corrected `qv_factor:v5_f9f12`. **`QV2_MODEL_VERSION` has no such indirection** — it is hardcoded
to `"qv_factor:v2"`, the row built 2026-07-28, three days *before* the corrections landed. So a
v1-vs-v2 comparison made today reads **0.158 against 1.731**, and v2 appears ~10× better entirely
because its series predates the fix.

This is the same class of hole the arms registry closed with `kernel_fingerprint()` — post-fix and
pre-fix artifacts silently incomparable while both carry the same name — reappearing in the factor
stack.

### NSI carried through the full ladder — the concern was wrong, but the verdict is a hair-line

NSI had never been measured through the borrow ladder, which is where v1 lost ~80% of its Sharpe.
The *a priori* worry was that NSI would be worse hit, since the short leg of net-share-issuance is
heavy issuers — small dilutive names, exactly the hard-to-borrow population. `qv_factor:v2_f9f12`
was rebuilt under current (fully corrected) code to settle it. **The worry was not borne out.**

| series (259 common months) | Sharpe | ann ret | maxDD | alpha %/yr | t |
|---|---:|---:|---:|---:|---:|
| v1 QV `v5_f9f12` | 0.158 | 0.76% | −18.2% | 0.29 | 0.30 |
| **v2 QV+NSI `v2_f9f12`** | **0.295** | 1.47% | **−16.8%** | 1.13 | 1.17 |
| NSI increment | **+0.137** | +0.71pp | **+1.4pp better** | +0.84pp | — |

corr(v1, v2) = 0.970. Paired monthly difference **+0.0588%/mo, t = +2.73**. Positive in both
halves (H1 0.652→0.738, H2 −0.218→−0.064). The drawdown *improves*, reversing the pre-correction
record where adding NSI deepened maxDD −7.2%→−10.4%.

Two instruments disagree, and the disagreement is the point:

- **Standalone selected Sharpe: fails.** Deflated Sharpe at `n_trials=8` (NSI was chosen from
  nsi / lowvol / momentum / growth / str / investment / accruals / size) gives probability
  **0.466**, and the no-skill benchmark — what the best of 8 trials shows with zero skill — is
  **0.3135, above v2's observed 0.295**. As a selected standalone number it is not evidence.
- **Paired increment: informative, and lands exactly on the line.** Pairing removes the 97% shared
  variance, so it resolves far faster: `design_power` says power **0.926** at n=259 and only 157
  months were needed for 80% — genuinely ACHIEVABLE, unlike N3 or arm C. But Bonferroni for the
  family of 8 requires |t| ≥ 2.734, and the observed t is **2.725 — short by 0.009**.

**Verdict: NSI survives the corrections but sits precisely on its own multiplicity boundary.**
Uncorrected it clears comfortably (2.73 vs 1.96); corrected for the search that found it, it misses
by a hair. That is not a win and not a null — it is a real, small effect measured with just enough
data to see it and not quite enough to claim it, and the honest move is to say so rather than pick
whichever instrument flatters. The live defect stands regardless: **`QV2_MODEL_VERSION` must stop
pointing at the pre-remediation `qv_factor:v2`**, whose 1.731 Sharpe is a measurement artifact.

---

## 3. Both recorded KILLs were made at ~30% power

New module `app/evals/design_power.py` (14 tests). It validates against numbers recorded before it
existed — N3's "0.842 @259mo, 0.912 @518, 0.954 @777" reproduces to within bootstrap noise — and
separates two quantities the registrations conflated:

| | N3 exclusion book | arm C calibration |
|---|---:|---:|
| observed bootstrap fraction | 0.824 | 0.772 |
| bar | 0.90 | 0.90 |
| **P(clear bar) at n=259 — power** | **0.363** | **0.296** |
| n for E[fraction] to reach bar | 491 mo (40.9 yr) | 766 mo (63.8 yr) |
| **n for 80% power** | **1348 mo (112.3 yr)** | **2101 mo (175.1 yr)** |
| verdict | NOT ACHIEVABLE | NOT ACHIEVABLE |

The recorded "~43 years" is the **expected-fraction** figure — where the statistic lands on
average. The probability of actually *clearing* 0.90 needs 112 years for N3 and 175 for arm C.

Both are on the books as KILLs. A test with 30% power that misses does not produce evidence of
absence; it produces no evidence. Neither result should be cited as a negative finding, and
re-registering them at an achievable bar is a live option rather than reopening a settled question.

---

## 4. The dominant failure mode now has an instrument

New module `app/evals/effective_config.py` (11 tests, one sabotage test per check, plus a
completeness test that fails when a check is added without one — it caught a real gap in this
work's own naming on first run).

Each check pairs a **claim the codebase makes** with the **runtime predicate** that must hold, and
resolves it by asking the consuming module — never by re-reading `os.getenv`, since re-reading the
environment is exactly the check that missed the original bug. First run found two live critical
incoherences:

- **`la_view_derivation` — FAIL.** The Lead Analyst system prompt states unconditionally: *"The
  view is NOT an agent parameter. finalize_report derives it server-side."* `_reconcile_enabled()`
  reads `LA_RECONCILE_VERDICT`, which **defaults off**. So the model is told its view will be
  derived, and its own view is accepted instead. This is the defect the Codex cost-discovery run
  spent USD 2.50 to find, and it is **still live in the default configuration**. A free check now
  catches it.
- **`qv_series_corrected` — FAIL.** The `QV2_MODEL_VERSION` staleness in §2.

Two checks passed non-trivially and are worth recording as verified rather than assumed:
`kernel_fingerprint()` assumes every inversion channel defaults OFF (`os.getenv(env, "0")`); all
seven really do, so it is not mislabelling accrued cells. And outcome winsorization is genuinely
off (F2), and the borrow treatment genuinely on (F4).

---

## 5. What was already done — the review was reading stale documents

Four actions were already built, several more thoroughly than specified. Recording this because the
review's own error is instructive: it was based on the memos and `docs/forecasting/`, and the code
had moved past them.

| action | state |
|---|---|
| Re-run admissions de-winsorized + block bootstrap | **BUILT** — `pod_orthogonality` de-winsorized, `bb.block_for(horizon, 30)` wired |
| Deflated Sharpe over the pod family | **BUILT** — live gate, `n_trials=22` documented as a lower bound citing the repair loop |
| Pin kernel version into the seal | **BUILT, better than specified** — `kernel_fingerprint()` resolves the live channel set per cell |
| Point `ff_alpha` at the books | **BUILT but never run** — now run (§1) |

The generalizable point: *verify against the code, not the write-up.* The same lesson the config
auditor mechanizes one level down.

---

## 6. Not done, and why

- **The allocator decision is currently vacuous.** With one admitted sleeve there is nothing to
  allocate between, so naming a primary allocator would be a decision without a subject. It becomes
  live again if a second sleeve is admitted, and it remains an owner decision, not a research one.
- **The reverse-DCF kernel fix is a research program, not a code change.** Six causes have already
  been measured and none explains the tail; the memos are explicit that the residual "needs a NEW
  channel, not a flag flip". Out of scope for an execution pass; sequencing (kernel before further
  arm spend) stands.
- **LLM-as-extractor is a new program**, correctly gated behind a PIT design and `process_gates` P1
  leakage, not something to start inside this pass.

---

---

## 7. Fixes applied (2026-08-20)

### 7a. The `qv_factor:v2` series pointer — FIXED

`QV2_SERIES_VERSION` added, mirroring v1's existing `QV_SERIES_VERSION` split: the **seal keeps its
name** (write-once; repointing it would fork the forward track) and the **analysis read moves** to
the corrected `qv_factor:v2_f9f12`. `rebuild_series_v2` and the `backtest_v2` CLI mode now read it;
`persist_qv2_book` and `run_monthly_forward_book` still seal under `qv_factor:v2`, which is correct.

Verified: the v2 series now reads **Sharpe 0.284** where it read 1.731. v2 does not feed the
allocator, so this had none of the exposure v1's equivalent bug had (that one was sizing the equity
leg on a trailing mean overstated 11.2×).

The auditor was also corrected: it now checks `QV2_SERIES_VERSION`, not `QV2_MODEL_VERSION`.
Checking a **seal identity** against a "must be corrected" list is a category error that would have
pressured exactly the wrong fix — repointing the seal.

### 7b. Seals that straddle the correction — DISCLOSED, not rewritten

`SEAL_CONSTRUCTION_AUDIT` in `qv_pod.py`, following `combined_book.SEAL_SLEEVE_AUDIT` exactly:
an empirical (book, anchor) → construction map, `None` for unclassified, and `is_current_construction`
failing **closed**. `audit_seal_constructions(conn)` is the completeness instrument — a new seal
nobody classified surfaces as unclassified instead of silently joining the pooled forward score.

Run against prod: 4 seals, 0 unclassified, and **`qv_factor:v1` confirmed as a mixed-construction
track** (2026-07-27 and 07-28 pre-remediation, 2026-08-06 post). It is hand-maintained for the same
reason `SEAL_SLEEVE_AUDIT` is: F12 is not env-gated, so the construction is a code vintage that
cannot be recovered from the environment afterwards, and commit time is only a lower bound on when
a build was live.

**Still open, and it is a decision not a bug:** whether to exclude pre-remediation anchors from
forward scoring. The labels now make partitioning possible; whether to partition changes what the
forward record claims, which is owner authority.

### 7c. N3 and arm C — RELABELLED

Amendment blocks added to `result-exclusion-book-v1.md` and `result-score-calibration-v1.md`. No
measurement re-scored, no result reopened, nothing adopted.

The arm C amendment is deliberately split, because the two halves of that result have different
standing: **the MVO kill is sound and is not a power problem** — arms B and D lost on drawdown
(−23.2% / −22.5% vs −8.3%), a large effect measured directly. Only **arm C's** 0.772-vs-0.90
near-miss was underpowered. `result-construction-lever-v1.md`'s "the optimiser is the problem, not
the alpha" stands untouched.

### 7d. Power declaration required for new registrations — WIRED

`book_registry.validate_power_declaration()` refuses a registration that does not declare its bar,
sample size and target effect, or whose bar is not achievable at that effect. The three committed
registrations (`book:v1`, `book:v2`, `book:v1-mo`) are **grandfathered by an explicit dated list**
rather than retro-invalidated — the same principle that keeps a sealed book's identity when its
analysis series moves.

Tested against the real history: replicas of N3's and arm C's designs are both **refused**
(`bar_not_achievable`), and the NSI paired design is **admitted** — so the gate is not inert.

### 7e. What was deliberately NOT fixed

**`la_view_derivation` remains red, and the baseline records it as known.** The mechanical fix —
setting `LA_RECONCILE_VERDICT=1` — is a behaviour change to the live Lead Analyst that alters
published verdicts and the accruing arms, so it is not mine to make. It also is not the right fix:
Codex already stood up `lead_analyst:reconciled-v1` (server-derived views at ±10%, separate
all-output ledger, not pooled with legacy) precisely to handle this properly. The correct path is
that successor, not a flag flip on the legacy path. What changed today is that the incoherence is
now **detected for free** instead of costing a paid run to discover.

## Reproduction

```
PYTHONPATH=. python -c "from app.evals import ff_alpha as fa; print(fa._summary_books(fa.run_books()))"
PYTHONPATH=. python -c "from app.evals import effective_config as ec; print(ec.format_audit(ec.audit()))"
PYTHONPATH=. python -m pytest tests/test_design_power.py tests/test_effective_config.py -q
```

Nothing here changes a sealed book, an allocator, or any pre-registration. Two new eval modules,
two new test files, one additive series rebuild under a new version id.
