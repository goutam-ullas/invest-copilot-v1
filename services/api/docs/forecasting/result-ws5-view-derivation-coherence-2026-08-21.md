# Result — the prompt now describes the behaviour that runs, and enabling reconciliation is gated

**2026-08-21 · workstream 5 (the claim contract) · no LLM spend.**

## The defect

`lead_analyst`'s system prompt asserted, unconditionally:

> The view is NOT an agent parameter. finalize_report derives it server-side from the
> probability-weighted expected price. **You DO NOT compute expected_price — the server does.**

`LA_RECONCILE_VERDICT` defaults **OFF**. So the model was told its view would be overridden,
and its view was accepted and published instead. `effective_config` flagged this CRITICAL as
`la_view_derivation` on 2026-08-19 and it was still live.

The consequence is not cosmetic. The model was conditioned to treat `view` as ignorable and to
put its judgement into the scenario tree — and then that ignorable field became the headline.
**No verdict-skill number computed across this boundary is cleanly interpretable**, because the
cohort mixes a régime the model was told it was in with the one it was actually in.

## The fix, and why it is structural rather than a text edit

The obvious repair is to correct the paragraph. That closes today's gap and leaves the trap: the
next person to flip the flag has to remember to edit prose in a 3,000-line prompt.

Instead the section is **selected from the live flag**:

```
_view_derivation_section() -> _VIEW_DERIVED_SECTION      if LA_RECONCILE_VERDICT
                              _VIEW_AGENT_CHOSEN_SECTION otherwise
```

Prompt and behaviour cannot diverge again in either direction. With the flag off the model is
now told its view **is kept**, is asked to compute the probability-weighted check itself, and
is instructed to either fix the scenario tree or state in `caveats` why the headline differs.
That is the honest instruction for the régime that actually runs.

### The coherence check had to be fixed too, or it became a false alarm

`effective_config._check_la_view_derivation` string-searched the *module source* for "view is
derived, not chosen". Both variants now live in that source as constants, so the search would
match forever and the check would fail permanently whenever the flag was off. **A permanent
false alarm is worse than the hole it closes** — it trains people to ignore a CRITICAL.

It now evaluates the **assembled section**. Three tests: coherent with the flag on, coherent
with it off, and — the one that matters — still FAILS when the prompt genuinely asserts
derivation while the flag is off.

## Enabling reconciliation is now explicitly gated on the band work

The natural next step is to turn `LA_RECONCILE_VERDICT` on, since a derived view fixes the
self-contradictory verdicts it was built for (UBER NEGATIVE with +50% DCF upside). **Do not do
that yet.**

`analyst_tools._VIEW_BAND_PCT = 0.10` — the derivation calls anything within ±10% of the
current price NEUTRAL, **a fixed band for every name at every horizon.** That is the same
defect measured today in `result-ws5-neutral-band-2026-08-21.md`: per-name mean |excess 3m
move| runs 2.4% to 34.8%, a **14.4× spread**, so one constant cannot fit both ends.

Enabling reconciliation today would **harden a measured-wrong threshold into the primary
output** — the headline verdict itself, not just its scoring. The order is:

1. vol-scale `_VIEW_BAND_PCT` the way `verdict_band` scales the scoring band, then
2. enable `LA_RECONCILE_VERDICT`.

Doing them in the other order makes the verdict worse in a way that is harder to detect than
the incoherence just fixed, because the output would look coherent.

## Standing

Prompt and flag are coherent in both states. The flag is unchanged — still OFF — and this
commit changes no verdict. 12 tests pass.
