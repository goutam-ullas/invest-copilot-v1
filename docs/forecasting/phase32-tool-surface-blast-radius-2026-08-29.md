# Phase 3.2 blast radius: the deletion list was wrong, and three sequence lists disagree

**Date:** 2026-08-29 · read-only survey, claims spot-verified against source

## The headline: 3 of 4 "deletable" tools are load-bearing

§5 of the architecture doc listed four tools to delete on the reasoning that they
were "not reconciler-enforced" and served the retired verdict goal. Three of them
carry measurement:

| tool | verdict | the consumer that decides it |
|---|---|---|
| `submit_valuation_scorecard` | **load-bearing** | rank midpoint → `valuation_rank` (`analyst_tools.py:7979` returns source `"scorecard"`) → sealed into `verdict_outcomes` (`verdict_outcomes.py:123,140`). Verified. |
| `run_scenario_valuation` | **load-bearing** | `evals/valuation_backtest.py:235`, two registered evals in `scenario_rigor_eval`, and the live `/valuation/blend` route |
| `run_scenario_stress` | **load-bearing** | one of ten gates in `pipeline_compliant_ok` (`routes/engines.py:8872`) → dashboard "Comp" column; also the `hard_anchor_verdict` anchor and the published expected price |
| `reconcile_scenario_methods` | **only safe deletion** | no eval, no renderer found; but it occupies `analyst_progress.STAGES` index 4, mirrored in `client.ts:1188` — removing it renumbers a user-visible progress bar |

**The error in the original reasoning was treating "not enforced" as "not
depended upon".** Those are unrelated properties. A tool can be optional to call
and still have its output scored by four evals.

## Three mandatory-sequence lists, none of which agree

| tool | system prompt | reconciler | `analyst_progress.STAGES` |
|---|---|---|---|
| `understand_symbol` | mandatory | **enforced** | ✓ |
| `propose_scenarios` | mandatory | **enforced** | ✓ |
| `run_scenario_valuation` ×3 | mandatory | **NOT enforced** | ✓ |
| `run_scenario_stress` | mandatory | **enforced** | ✓ |
| `reconcile_scenario_methods` | mandatory | **NOT enforced** | ✓ |
| `submit_valuation_scorecard` | mandatory | **NOT enforced** | ✓ |
| `adversarial_challenge` + `bull_champion` | mandatory | enforced, with an echo escape hatch | — |
| `submit_narrative_sensitivity` | mandatory | enforced *elsewhere* (`analyst_tools.py:9928`) | **ABSENT** |
| `segment_model` | absent | **enforced conditionally** | — |

## Two docstrings asserted the opposite of the code

Both corrected today, because the wrong deletion list came directly from
believing them:

- `_reconcile_scenario_pipeline_checks` claimed it validates *"run_scenario_valuation
  was called for all 3 scenarios"*. **`scenario_valuation_` appears zero times in
  the function body** — verified by line-range grep.
- `_echo_vs_recorded_errors` claimed a missing recording *"is already caught by the
  pipeline-stage checks"*. Nothing catches it. A run that skips
  `run_scenario_valuation` entirely passes every gate.

## What makes 3.2 non-atomic

`tests/test_methodology_page_matches_engine.py` regex-scrapes the scorecard
dimension list out of `analyst_tools.py` **and** the stage-count heading out of
`lead_analyst.py`, then asserts the published methodology page in `apps/web`
matches — the exact strings `"six-dimension"` and `"seven-stage"`, and one
numbered row per stage. A tool-surface change is therefore a **backend + frontend
change in one commit**, or the published page starts lying.

`tests/test_scorecard_divergence_persisted.py:127` goes further and asserts a
**literal source line** — `'"scorecard": verdict.get("_scorecard")'` — so editing
that line at all fails the suite.

## Recommendation: do not run 3.2 as designed

Deleting three load-bearing tools would silently break four evals, a compliance
dashboard, a live blend route and a sealed measurement column. What is available
now, in increasing risk:

1. **Reconcile the three sequence lists** and delete `reconcile_scenario_methods`
   — the only genuinely safe removal, at the cost of renumbering a progress bar.
2. **Decide what `valuation_rank` should mean** once the blended verdict is
   retired. It is sealed, and the scorecard is currently what sets it, so the
   scorecard cannot go until that question is answered.
3. Everything else waits on that answer.

## Unsettled, flagged rather than guessed

- `reconciliation_insights` has no renderer I could find, but `ValuationTab.tsx`
  is 1400+ lines and spreads `scenarioDetail`; worth one manual pass.
- `eval_external_validation._metric_internal_consistency` reads
  `checklist.scores.composite`, which has no writer on the LA path — probably
  dead for `lead_analyst:v1` rows, not executed to confirm.
- `_LEGACY_TOOL_SEQUENCE_TEMPLATE` declares a fourth, different sequence when
  `LA_SCENARIO_PIPELINE=0`. Prod sets it to 1, so the branch is dormant.
