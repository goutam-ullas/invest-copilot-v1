# `implied_frontier` — measured, and committed on merit

Plan step 4 of the 2026-08-02 DO list
([`lead-analyst-remediation-plan-v1.md`](lead-analyst-remediation-plan-v1.md)):
*"Commit or delete `implied_frontier.py`. It was withheld because it rested on
the broken `margin_start`; that is fixed and live, so it is unblocked. Re-measure
and decide on merit — do not leave it untracked indefinitely."*

**Decision: COMMIT**, with one defect found by the measurement and fixed before
committing. Nothing imports the module; no read path changes.

Zero LLM spend. Read-only (`persist=False` throughout).

---

## 1. Why it was blocked, and why it is not any more

The module reports the SET of (growth, margin) pairs consistent with spot instead
of the single tie-break the point solve publishes. It was written 2026-08-01,
validated on 18 names, and deliberately **not** committed: its numbers rested on a
`margin_start` that was wrong for ~77% of names, so committing it would have
enshrined a defective input in a reporting layer.

Both halves of that blocker are gone:

* Phase 0 fix A is **live in prod** (`XE_INVERSION_MARGIN_START_LATEST=1`), so
  `margin_start` is the latest FY margin rather than a 5-FY average.
* `ce07452a` repaired `build_pit_kernel` — the module's own entry point — to
  delegate to `xe._margin_now` and pass `s2c`/`maint_pct`. Before that fix the
  helper built a *different* kernel from production, so any measurement through it
  would have been measuring the wrong thing.

## 2. The decision rule, declared before the run

Written into `scripts/xe_frontier_measure.py`'s docstring and committed with it:

> * COMMIT if (a) coverage is high enough to be a product surface — a frontier for
>   ≥70% of the universe — AND (b) the median CAGR range across the grid exceeds
>   5pp, i.e. the tie-break is materially load-bearing.
> * DELETE if coverage is poor or the median range is under ~2pp.
> * REPORT AND DECIDE BY HAND in between.

## 3. Result — ru:v2, n=122, anchor 2026-08-02, fixes A+B live

| | |
|---|---|
| universe (`ru:v2`) | 122 |
| kernel invertible (point solve produces a number) | **93 (76%)** |
| frontier returned | **74 (61% of universe, 80% of invertible)** |
| median CAGR span across the grid | **16.9pp** |
| span p25 / p75 | 12.9pp / 23.6pp |
| span min / max | 3.9pp (MSFT) / 38.4pp (BABA) |
| names with span > 10pp | **61 of 74** |
| grid points solved (of 6) | 6 on 41, 5 on 16, 4 on 13, 3 on 4 |

**(b) passes by more than 3×. (a) fails as written, at 61%.** So this lands in the
declared "decide by hand" branch, and the hand decision is COMMIT, for two reasons
stated plainly:

1. **The denominator in (a) was mis-specified by me.** The frontier is a
   *replacement for* the point solve's number, not a new surface, so the
   meaningful denominator is names where the point solve produces a number at all
   — 93, not 122. On that denominator coverage is **80%**. I am recording the
   error rather than quietly re-cutting the rule; a denominator chosen after
   seeing the number is exactly how a rule stops being a rule.
2. **The claim the module exists to make is confirmed with a large margin.** The
   published "the market implies X% revenue growth" is one draw from a set ~17pp
   wide. That is not a rounding question.

## 4. What the numbers actually say

**The tie-break is load-bearing, and the point solve does not sit at the middle of
its own frontier.** The point solve's terminal margin differs from today's margin
by a median +2.1pp (p90 +8.1pp), so the flat-margin frontier point and the
published number differ by a median **2.6pp**, p90 **11.7pp**, max **21.4pp**.

**It does not rescue the tail.** Six measured causes have failed to explain PANW
and AVGO, and the frontier is not a seventh:

| | margin now | point solve | frontier range | consensus |
|---|---|---|---|---|
| PANW | 17.2% | 39.0% | 29.2% – 44.1% | 14.7% |
| AVGO | 40.8% | 34.8% | 27.3% – 35.5% | 7.6% |

Even granting PANW a **+20pp** terminal-margin expansion (17.2% → 37.2%), the
price still demands 29.2% revenue CAGR against a consensus of 14.7%. The frontier
narrows the story; it does not close the gap. That is consistent with the
handover's standing conclusion — *these prices embed expectations no assumption
set justifies* — and it is worth having a second instrument agree.

**Where the range is narrow, it is narrow for a reason.** MSFT 3.9pp and META
4.8pp are high-margin names near the `mstar` ceiling, so the grid has little room
above them. The wide end (BABA 38.4pp, LI 33.9pp, CMI 31.0pp) is low-margin names
where a 20pp margin move is enormous relative to the base.

## 5. The defect the measurement found, and the fix

Seven names came back with a **single** solved grid point and a span of
**0.00pp** — NVDA among them, whose 61.7% margin sits above `_MSTAR_HI = 0.60`, so
every offset from 0pp up was clipped and only −5pp survived. `_describe` then
rendered *"consistent with 21.1%–21.1% depending on the terminal margin assumed"*,
which reads as a range and is not one.

That is precisely the failure the module's own docstring disclaims — *"never a
partially-filled frontier presented as complete"* — so the point solve's
overconfidence would have been replaced by a differently-shaped overconfidence.

Fixed: `_MIN_POINTS = 3` (`XE_FRONTIER_MIN_POINTS`), below which the module
returns `None`. **The cost is stated rather than hidden: frontier coverage falls
87 → 74 of 122.** The §3 table is the post-guard measurement; the pre-guard run
had median span 15.4pp over 87 names, and the 13-name coverage difference is
exactly the seven 1-point grids plus six 2-point ones.

`tests/test_implied_frontier.py` pins it, including that the guard is what causes
the `None` (dropping the minimum to 1 returns the one-point frontier).

## 6. Tests

Nine tests, no DB, no network, synthetic context so arithmetic is the only thing
under test. The two that carry the module's claims:

* **every returned point reprices to spot** — checked against `implied_price`
  directly, not against the module's own bisection (within 0.5%);
* **the substitution is monotone and material** — a higher terminal margin must
  require less growth, with a span that does not collapse.

Plus the disclaimed failure modes: no clamped endpoint returned as a solve, no
partially-filled frontier, missing inputs return `None` and never raise.

**Mutation-checked rather than assumed.** Making the unreachable-spot guard return
a clamped endpoint fails 2 tests; making the grid ignore its own terminal margin
fails 2 others. A test suite that passes against a broken module is not evidence.

## 7. What is deliberately still not done

* **Not wired into any read path.** Nothing imports it. Whether to publish a range
  instead of a number on the Brief is a product decision, and it sits inside the
  larger open question of whether to surface the implied bar at all — which the
  plan's DECIDE item argues against on the grounds that the bar is mostly a style
  score.
* **The spreads are a LOWER BOUND.** The module varies only `mstar`, holding `lam`
  and `T` fixed, so the true feasible set is wider than 16.9pp median.
* **It imports nothing from consensus, on purpose.** Anchoring the margin prior on
  sell-side estimates is the cheap fix and the wrong one here: it would degrade
  the independence metric (ρ 0.49, 30% direction disagreement) *by construction*,
  manufacturing agreement and then reporting it as a finding.

---

## Artifacts

| file | contents |
|---|---|
| `artifacts/xe_implied_frontier_2026-08-02.json` | per-symbol frontier over ru:v2 at anchor 2026-08-02, with the kernel flag snapshot |
| `scripts/xe_frontier_measure.py` | the measurement, with the decision rule in its docstring |
| `tests/test_implied_frontier.py` | 9 tests |
