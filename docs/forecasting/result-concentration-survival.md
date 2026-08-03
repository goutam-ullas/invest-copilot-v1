# Result: concentration test is INCONCLUSIVE — and the avoid-side thesis gets no support

*2026-08-03 · resolves `prereg-concentration-survival-v1.md` · `scripts/measure_concentration_survival.py`*

## 1. Verdict

**INCONCLUSIVE**, per the pre-registration's third branch: *"MDE too wide to separate them →
INCONCLUSIVE; report the MDE and do not proceed on assumption."*

The primary endpoint fails **directionally** but not **statistically**. Both halves of that sentence
are load-bearing and neither may be dropped.

## 2. The numbers

256 common months (2005–2026), identical cells / sector-neutrality / winsorisation / borrow /
cost model to `qv_pod.rebuild_series`. Only construction varies. All arms net-zero by per-leg
truncation and rescale.

| arm | avg names | Sharpe | paired Δ vs T (ann) | bootstrap CI (monthly) | frac > 0 |
|---|---|---|---|---|---|
| **T** — full tercile | ~1000s | **0.127** | — | — | — |
| C50 | 50.5 | 0.264 | — | [−0.0037, +0.0139] | 0.840 |
| C30 | 33.0 | 0.079 | +1.21% | [−0.0064, +0.0088] | 0.665 |
| C20 | 18.9 | 0.258 | +6.64% | [−0.0041, +0.0156] | 0.893 |
| **S_only** (avoid side) | 19.0 | **−0.099** | −3.43% | [−0.0136, +0.0067] | 0.240 |
| **L_only** (select side) | 55.0 | **0.360** | +7.80% | [−0.0015, +0.0158] | 0.949 |

**Power, computed BEFORE any arm was judged**, as pre-registered:

| | |
|---|---|
| n months | 256 |
| incumbent monthly vol | 1.378% |
| **MDE, annualised return** | **2.89%/yr** |
| **MDE in Sharpe terms** | **0.606** |

## 3. Why this is INCONCLUSIVE and not a refutation

**P2 predicted S_only clearly stronger than L_only.** Observed: S_only **−0.099**, L_only **0.360** —
not merely weaker, but the opposite sign. That is a clean directional failure of the prediction.

**But the gap is 0.46 in Sharpe against an MDE of 0.606**, and **every bootstrap CI includes zero**.
No arm is statistically distinguishable from the incumbent. The measurement cannot separate these
arms at this sample size, so it cannot confirm the refutation either.

The script's own auto-reading — *"AVOID-side edge is BREADTH-DEPENDENT"* — is a **direction-only**
check and is **overridden here** by the pre-registered rule. Reporting the dramatic version would be
exactly the error the pre-registration existed to prevent.

**Two supporting diagnostics that the arms are noise-dominated:**

* **Non-monotone in N**: 0.264 / 0.079 / 0.258 at 50 / 33 / 19 names. If concentration mattered
  systematically there would be a trend; there is scatter.
* **Harness validation**: T = 0.127 against the construction-lever result's independently measured
  L/S tercile Sharpe of 0.170. The machinery is measuring the right object.

## 4. What DOES follow

**The avoid-side thesis gets no support, and the plan's Layer 2 must not assume it.** The framework
argued the engine's skill is on the AVOID side and that this could be harvested in a concentrated
book. At 19 names the avoid side earns a **negative** Sharpe. That is not a refutation at this power,
but it is emphatically not evidence for the thesis, and Layer 2 may not proceed as though it were.

**A surprise worth flagging rather than smoothing over.** The D0 finding says the worst decile
underperforms by −1.02% (t −4.26), so a concentrated short of the worst names ought to be the
strongest arm. It is the weakest. Two candidate explanations, both untested:

1. **Borrow exclusion removes the edge.** `BORROW_EXCLUDE_HTB` drops exactly the hard-to-borrow names
   — and the `ftd_pod` work found that *"high-fails names SQUEEZE UP, untradable"*. If D0's
   underperformance concentrates in unborrowable names, the tradable short leg is the residue after
   the edge has been removed. **This is the same finding as `ftd_pod`'s short leg at −0.898.**
2. **Tercile ≠ decile.** Even at 19 names the selection is per-sector, so it is not literally D0.

Explanation (1) would mean the avoid-edge is real but **structurally unharvestable on the short
side** — which is a different and more useful conclusion than "it needs breadth". It is also directly
testable by re-running with `BORROW_EXCLUDE_HTB=0` and comparing.

## 5. What must NOT be concluded

* **Not** "concentration is fine" — C50/C20 look better than T, but every CI includes zero and the
  pattern is non-monotone. That is noise, not a finding.
* **Not** "the avoid-edge is dead" — the test lacked power to establish it.
* **Not** "there is an evidence-backed concentrated equity strategy below ~$1M." There is not. The
  plan's small-AUM equity thesis remains **unsupported**, which was the pre-registered gate.

## 6. Per the pre-registration: no re-cut

No alternative N, no alternative horizon, no subgroup. One run, one verdict. The one follow-up that
is *not* a re-cut is the borrow-exclusion control in §4 — it tests a stated mechanism rather than
searching for a surviving specification, and it should be pre-registered separately.

Reproduce: `python scripts/measure_concentration_survival.py`

---

## 7. What this closes downstream

The pre-registration made items B(curve) / E / G conditional on this gate. It returned **no support**,
so they are **deferred, not completed**:

| plan item | status | why |
|---|---|---|
| **B** — derive min position | **done** — the constant is derived from whole-share shorting | |
| **B** — extend `qv_capacity.AUMS` below $50M | **DEFERRED** | `AUMS` is unchanged at `(5e7 … 2.5e10)`. Extending it naively yields a **flat, uninformative curve**: the cost model is purely proportional, so square-root impact → 0 at small size. Making it informative requires modelling **granularity** into the cost function — real work, and work in service of a thesis this result does not support |
| **C** — Sharpe-vs-N | **answered by §2** | the arms *are* the curve (50 / 33 / 19 names vs full tercile); all differences sit inside the MDE |
| **E** — veto/fragility overlay | **DEFERRED** | explicitly conditional on the avoid-side edge concentrating. It did not |
| **F** — pod retirement rule | **NOT BUILT** | the audit (`result-pod-admission-audit.md`) is a report; no rule exists, and retiring on the DSR bar was retracted as multiplicity-laundering |
| **G** — policy layer | **DEFERRED** | a chooser over a set with no forward-validated members |

**This is the gate working as designed.** The pre-registration said the honest outcome might be "no
evidence-backed equity strategy below ~$1M — a finding, not a failure." That is approximately where
it landed, and the correct response is to stop building downstream of it rather than proceed on an
unsupported premise.
