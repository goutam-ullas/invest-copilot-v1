# A.2.3 — tax alpha: NOT APPLICABLE as specified

*2026-08-20 · resolves the A.2.3 work item in `plan-risk-core-and-conviction-sleeve-2026-08-20.md`
· zero compute, zero spend*

## Result

**The measurement was not run, because its premise does not hold for this owner.**

A.2.3 proposed quantifying direct-indexing tax alpha, on the reasoning that "if direct indexing
delivers 50–100bps after tax, it exceeds the entire QV active edge at far higher certainty."
That reasoning is imported from **US** practice, where tax alpha comes from harvesting losses on
individual positions to offset realized capital gains, and where the benefit is the time value
of the deferral plus short-term/long-term rate arbitrage.

The owner mandate recorded throughout this repo is **Dutch**, and the recorded provisional
regime is **Box 3**, which taxes a *deemed* return on net assets rather than realized gains.

**Under a deemed-return regime there is no realized-gain liability to offset, so harvesting a
loss produces nothing.** The mechanism the entire estimate depends on is absent. No simulation
would have changed that, and running one would have produced a precise number for a benefit
that cannot be collected.

## What the repo already records

- `dutch-tax-specialist-evidence-request-2026-08-05.md` has an open request to *"Confirm the
  Dutch tax classification and treatment of this individually owned IBKR Ireland account,
  including whether Box 3 is the applicable regime."*
- The stated posture is explicit and correct: the engine *"will not infer a zero-tax treatment
  or represent provisional Box 3 assumptions as specialist-confirmed methodology."*
- Box 3 calculation base is recorded at 1 January 2026, EUR 259,270.17, as an *"accepted
  provisional all-assets-as-investments research assumption."*

So Box 3 is **provisional, not confirmed**. This note therefore records A.2.3 as
*not-applicable under the provisional regime*, not as *settled*.

## Two live caveats

**1. The regime is legislating toward actual returns.** The Netherlands has an announced Box 3
reform moving from deemed to actual-return taxation. If and when that lands, realized losses
may become meaningful and **A.2.3's premise could revive**. This item should be reopened on a
change of law, not treated as permanently closed. Confirming the timing and shape of that
reform is a specialist question, not a research one.

**2. The real tax question for this owner is withholding, not harvesting.** Dividend
withholding leakage differs between holding US securities directly and holding them inside an
Irish-domiciled UCITS wrapper. That is a genuine, measurable difference — and it is already in
flight: `v22-equity-architecture-cost-tax-withholding-spread-overlay-v1-2026-08-20` measures the
cost side (weighted candidate median half-spread 11.62bps vs SPYI 14.61bps; median-case ongoing
rebalance drag 0.50bps annualised) and correctly states *"Withholding and Dutch tax are not
applied to ranking"* pending specialist confirmation.

**That work is blocked on an owner action — obtaining Dutch specialist evidence — not on
research capacity.**

## Consequence for the plan

A.2.3 was named in the amended plan as *"the highest-value open item"* and *"the one open
measurement that could still change the picture materially."* That is now withdrawn. With
Part A's core claim already refuted by A.2.2, **Part A has no remaining open measurement that
could rescue it.**

What survives of the core is: hold the market, and carry D0 and the crisis hedge as separately
registered, separately benchmarked experiments.

## Method note

This is the cheapest result in the programme: a jurisdiction check that took minutes and
avoided an hours-long simulation whose output would have been unusable. It belongs beside the
power-analysis discipline — *establish that the quantity is collectable before measuring it
precisely*, which is the same failure mode as setting a threshold before checking it is
achievable.
