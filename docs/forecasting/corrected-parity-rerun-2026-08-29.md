# Re-run under corrected parity: one headline moves, one finding is refuted

**Date:** 2026-08-29 · deterministic, no LLM spend
**Why:** all seven DCF v2 flags were missing from `prod-parity.env`, so every
measurement before today priced on a different kernel than production
(`DCF_AFTER_TAX_WACC_ENABLED` alone moved AVGO's WACC from a flat 0.1158 to
0.11364510753203218).

---

## The frontier measurement is robust

| | before | after |
|---|---|---|
| universe | 122 | 122 |
| kernel solves | 95 | 95 |
| frontier produced | 77 | **82** |
| median CAGR span | 17.1pp | **16.8pp** |
| share span > 5pp | 97.4% | 95.1% |
| share span < 2pp | 0.0% | 2.4% |
| median implied 5y CAGR | 12.4% | **11.3%** |

**The underdetermination result stands.** A median 16.8pp span across 82 names,
95% above 5pp — the price does not identify a growth rate, the prior does. That
was the foundation of the whole architecture and it survives the correction
essentially unchanged.

The one systematic shift is the level: implied CAGRs fall ~1.1pp, which is what
an after-tax WACC should do — a lower discount rate needs less growth to justify
the same price. The *width* of the substitution curve barely moved, which is the
quantity the argument rests on.

## Phase 2.1's headline moves: 63% → 78%

| | before | after |
|---|---|---|
| scored | 46 | 40 |
| **authored base inside `cagr_range`** | **63%** | **78%** |
| misses | 17 | 9 |
| direction | 10 below / 7 above | 7 below / 2 above |
| beyond one full span | 8/17 | 3/9 |

The off-frontier rate is **22%, not 37%**. Track B was materially less detached
from the price it values against than reported. §2.4a's basis survives — the
misses are still directional and a third are still beyond a full span, so "some
authored rates are genuine disagreements rather than noise" holds — but the
magnitude was overstated by 15 percentage points.

## REFUTED: misses do not concentrate where the frontier is narrow

| median span | hits | misses |
|---|---|---|
| before | 11.2pp | **5.0pp** |
| after | 11.1pp | **10.4pp** |

This was stated confidently, written into the architecture doc, used to justify
risk 1c, and described as *"two independent measurements pointing at the same
failure mode"*. It was an artifact of the wrong DCF kernel. There is no
concentration.

**The second of those "two independent measurements" is now also suspect.** The
2.9 gate found instability concentrated on MSFT (4.1pp span) and AVGO (8.1pp) —
measured under the same wrong kernel, and the spans themselves are
kernel-dependent. That was 40 LLM calls, so it has not been re-run; it should not
be cited as established until it is.

## What this says about the process

The frontier numbers were reproducible and survived. The Phase 2.1 numbers moved.
The difference is that the frontier measures a property of the price-and-kernel
system, while Phase 2.1 measures a *relationship between two things that both
move with the kernel* — and those are exactly the measurements a config
divergence corrupts.

Also fixed: the original frontier measurement script did not exist. It was
ad-hoc and never committed, so its numbers were not reproducible by anyone. It is
now `scripts/measure_implied_frontier.py`, verified against the artifact's own
`universe_sha`, and the artifact records the **full `kernel_config` and
`kernel_id`** rather than four inversion channels — the omission that let a
non-production kernel go unnoticed in the first place.
