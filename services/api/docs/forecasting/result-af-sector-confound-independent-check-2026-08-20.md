# Independent check of the af sector-confound finding

*2026-08-20 · re-derived from the git-tracked cohort + one read-only sector join · zero LLM
spend · responds to `result-af-sector-confound-2026-08-20.md` (`56b72498`,
`claude/integration-2026-08-20`)*

## Verdict: CONFIRMED, with two qualifications that change the magnitude, not the direction

I re-derived this rather than accepting it, because it changes B.4.1's acceptance criteria.

| signal | QV only | QV + sector, signal only | QV + sector, **outcome too** |
|---|---:|---:|---:|
| af (`sig_ev_div`) | **0.1061** | 0.0122 | **0.0054** |
| holistic (`sig_base`) | **0.0678** | 0.0175 | **0.0626** |
| random (`sig_rand`) | −0.0670 | −0.0554 | −0.0561 |

**The QV-only figures reproduce exactly** (0.1061, 0.0678). **The sector-controlled figures
reproduce once the residualisation is matched**: my 0.0054 vs their 0.0055 for af, 0.0626 vs
0.0674 for holistic. The core claim holds — **af's edge is largely sector exposure and the
holistic read's is not.**

## Qualification 1 — "~95%" is measured against zero, and zero is the wrong reference here

The sender flags this themselves ("absolute levels in this frame are unreliable") and then
states the loss against zero anyway. Against the panel's own measured null floor:

| signal | above null, QV only | above null, sector-controlled | loss |
|---|---:|---:|---:|
| af | +0.1731 | +0.0615 | **−64%** |
| holistic | +0.1348 | +0.1187 | −12% |

**af loses ~64% of its above-null edge, not 95%**, and it is not at zero — it sits ~+0.06
above its own null. The differential against holistic (−64% vs −12%) is large and decisive, so
the conclusion is unchanged. The number quoted to justify it should not be.

## Qualification 2 — nothing is significant post-control at this n

90% anchor-block bootstrap (2,000 resamples over 19 anchors, seed 17), sector-controlled:

| signal | CI |
|---|---|
| af | [−0.0427, +0.0703] |
| holistic | [−0.0507, +0.0804] |
| random | [−0.1098, +0.0076] |

**Every interval straddles zero.** So no post-control *level* is readable — only the
differential, which is what was claimed. Note also the random control's interval is almost
entirely negative, reproducing the known panel-specific null-floor problem.

## A residualisation choice that must be pinned, or the next run will disagree with this one

Controlling sector on the **signal only** gives af 0.0122 *and* holistic 0.0175 — **both
collapse**, because raw returns retain sector variation that neither neutralised signal can
predict. That is mechanical attenuation, not evidence about either signal.

Controlling it on **signal and outcome** is the correct test of "does this predict
*within-sector* returns", and it is what separates af from holistic.

**The acceptance criterion must name the outcome-neutralised variant explicitly.** A future run
that silently picks the signal-only variant would conclude both signals are dead and would be
wrong.

## Numerical hygiene

`lstsq` and `pinv` agree to 1e-5 on all three signals. The `divide by zero encountered in
matmul` warnings emitted during the run are cosmetic — checked, not assumed, because a trivial
matmul on this machine does **not** warn, so the usual "spurious Accelerate warning" excuse
does not apply here.

## Adopted for B.4.1

The second acceptance criterion is accepted, restated:

- **(a)** af's orth-IC, measured **outcome-neutralised on sector**, moves from +0.0054 back
  toward its raw value — judged **relative to the panel's null floor**, not to zero, and
  reported with its bootstrap CI rather than as a point.
- **(b)** sector dispersion of the implied bar shrinks from the current −46.3% (Industrials) to
  +27.9% (Basic Materials) spread.

Both bars are declared here, before the repair is written.

Also adopted: the sealed-seat two-key hazard (any new channel goes through the same
`apply_fix` + `XE_INVERSION_*` mechanism, with `test_apply_fix_default_off_protects_seat`
extended), and the fingerprint hazard (`kernel_fingerprint()` must enumerate any new channel —
the same class of hole as the `QV2_MODEL_VERSION` staleness found on 2026-08-19).

The lead is worth taking: fixes #3 (`quality_wacc_compression`, the discount-rate channel) and
#2b (`quality_exit_premium`) were graded marginal on **level** grounds and their effect on
**sector dispersion** was never measured. Re-grading them against criterion (b) comes before
writing any new channel.
