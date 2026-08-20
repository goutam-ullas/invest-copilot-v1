# Pre-registration: D0-exclusion forward track (v2)

**Committed:** 2026-08-20
**Status:** DRAFT — not sealed. Sealing starts a clock and creates a write-once commitment;
that is an explicit action, not a side effect of writing this file.
**Supersedes as a design:** `prereg-exclusion-book-v1.md` (N3), whose primary endpoint is now
known to have been unachievable.

---

## 1. Why v1 needed replacing

N3 tested E1 (exclude the bottom score decile) against arm A (top tercile, production) and
recorded a **KILL**. Gates 2, 3 and 4 passed — including the *mechanism* gate — and every
directional prediction in its §2 held. Gate 1 missed at **0.824 against a required 0.90**.

Achievable power at the observed effect, computed for the first time
(`app/evals/design_power.py`):

| | value |
|---|---:|
| implied standardized effect | **0.93 standard errors** |
| P(clearing the 0.90 bar) at n = 259 | **0.363** |
| n for 80% power at that bar | 1,348 months (**112 years**) |
| the bar that *is* 80%-powered at n = 259 | **0.535** |

A 0.535 bar is barely above a coin flip. **There is no meaningful threshold on the IR
difference that this data can support**, so v1's endpoint was not merely strict — it was
unusable in either direction, and its miss carries no information about E1.

## 2. The design change, and the measurement that forces it

The two candidate endpoints are estimated with wildly different precision:

| endpoint | observed effect, in standard errors |
|---|---:|
| IR difference (E1 − A) | **0.93** |
| tracking-error variance ratio | **10.8** |

A variance ratio has SE ≈ √(2/n) per series in logs; a mean difference does not benefit that
way. E1's TE is 1.47% against A's 2.87% — a halving, at ~11 SE — while its return advantage
is under one SE.

**So the primary endpoint becomes the risk properties, and the return difference is demoted
to descriptive.** This is not a softer test. It is the test the data can actually resolve, and
it matches what E1 is being proposed *for*: the plan's core is a risk-engineered book, not a
return-seeking one.

## 3. Endpoints

**PRIMARY (gated).** All three must hold on forward data:

| # | endpoint | bar | rationale |
|---|---|---|---|
| P1 | TE(E1) / TE(A) | ≤ 0.75 | observed 0.51; ~11 SE, comfortably powered |
| P2 | turnover(E1) / turnover(A) | ≤ 0.75 | observed 0.48; the v1 mechanism gate, which passed |
| P3 | active maxDD(E1) | not worse than A's | observed −5.7% vs −8.3% |

**SECONDARY (reported, NOT gated).** Cumulative active-return difference and paired IR
difference, with the CI. Declared in advance as underpowered at **0.93 SE** — reported so the
record is complete, never used to adopt or reject.

**Multiplicity.** Three primary endpoints, Bonferroni: adjusted α = 0.05 / 3 = **0.0167**.
No fourth endpoint may be added without a new registration id.

## 4. Decision rule, fixed before any forward data exists

- **ADOPT** at 24 matured anchors if P1, P2 and P3 all hold at the adjusted α.
- **KILL** if any primary reverses direction at 36 anchors — i.e. E1 shows *higher* TE or
  *higher* turnover than A.
- **CONTINUE** otherwise. An indefinite continue is an acceptable outcome, not a reason to
  loosen the rule.
- Adoption on the SECONDARY endpoint alone is **not permitted** under any result.

## 5. Validity conditions

Violating any of these invalidates the RUN, not the result:

- outcome winsorization OFF (`realized.WINSOR_REALIZED_ENABLED` is False)
- both arms constructed from the same panel, same anchors, same cost model
- long-only ACTIVE measurement against the sector-matched benchmark
  (`forward_ledger.sector_matched_benchmark`) — never absolute return, which is market beta
- CIs from the circular block bootstrap with block = horizon ÷ anchor spacing
- the construction fingerprint is recorded per seal (`qv_pod.SEAL_CONSTRUCTION_AUDIT`); a
  construction change mid-accrual voids the accrued anchors rather than silently pooling them

## 6. What this registration does not claim

E1 has **no established return advantage** and this design does not seek one. Its case is
lower tracking error, lower turnover and a shallower active drawdown at roughly two-thirds of
A's active return — a risk-engineering claim.

It also inherits the limits of the leg it sits on: the underlying long-only book's active
return is measured against an equal-weight sector-matched universe, not an index, and its
absolute return over 2005-2026 was 9.8%/yr against a market that returned 12.4%. Nothing here
implies E1 beats an index fund.

## 7. Power statement (required by `book_registry.validate_power_declaration`)

```
power: {bar: 0.75, n_periods: 259, target_power: 0.80, delta_ir: <TE-ratio effect>}
```

The primary endpoints are ratio statistics rather than IR differences, so the power
declaration is recorded here as the measured SE multiple (**~11 SE** for P1/P2) rather than
through `assess_bar`, which is specified for mean-difference designs. **A future revision
should extend `design_power` to cover ratio endpoints**; until it does, this registration
states its power arithmetic explicitly rather than claiming a gate it did not run.
