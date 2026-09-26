# Decision Product Analytics

_Updated 2026-09-26._

## Product question

Does Dawo help an investor turn a material portfolio question into a reasoned decision they can keep and revisit?

Research quality remains an input and keeps its own evaluation suite. It is not the product north star: an accurate read that never changes or records a decision has not delivered the core value.

## North star

**Weekly durable decisions:** unique users who save or deliberately revise at least one Investment Decision Record in a rolling seven-day period.

Report this with two guardrails:

- **Personal evidence rate:** share of saved records preceded by a portfolio-specific insight and a viewed consequence.
- **Revisit usefulness:** share of reopened records that are reaffirmed, revised, or retired with a reason rather than abandoned.

Do not publish performance or accuracy rates until the rated sample meets the minimum encoded by the Decision Ledger. Reaffirming or revising a decision is not the same as confirming or refuting an investment view.

## Primary funnel

| Step | Event | What it proves |
|---|---|---|
| 1. Decision opened | `decision_started` | The workspace surfaced a question worth examining |
| 2. Personal insight seen | `decision_personal_insight_viewed` | Dawo used this portfolio, not a generic template |
| 3. Consequence explored | `decision_consequence_viewed` | The user tested what a target would change |
| 4. Target committed | `target_committed` | The user chose an intended position or mix |
| 5. Record saved | `decision_record_saved` | The decision became durable and watchable |
| 6. Watch revisited | `decision_watch_opened` plus lifecycle status | The record remained useful after the initial session |
| 7. Record exported | `decision_record_exported` | The artifact was valuable outside the product |

Keep the legacy `decision_scope_selected`, `decision_saved`, and `watch_created` events during migration. New reporting should use the canonical events above.

## Activation

A new user is activated only after all of the following:

1. A portfolio is present.
2. A decision is opened.
3. At least one portfolio-specific insight is shown.
4. At least one target consequence is explored.
5. A Decision Record is saved with a revisit condition.

Track median time from `decision_started` to personal insight and to saved record. Segment by decision type, portfolio source, demo versus signed-in, and whether tax-lot data was available.

## Weekly review

Review these together, by cohort:

- Decision start to personal insight conversion.
- Personal insight to consequence exploration conversion.
- Consequence exploration to saved record conversion.
- Median time to first personal insight.
- Median time to saved record.
- Records with at least one explicit revisit condition.
- Watch views per saved record after day 1.
- Revisited records resolved with a reason.
- Demo decisions that survive signup and portfolio connection.

Do not optimize raw screen views, chat volume, candidate clicks, or record count without the downstream quality guardrails.

## Research and system quality

Maintain the existing research evaluation endpoints and nightly quality gates for freshness, evidence depth, valuation coverage, calibration, and data quality. Treat them as reliability constraints on the decision product. A regression in those gates can invalidate a funnel improvement, but a gate improvement alone does not establish product-market fit.

## Qualitative evidence

For every design-partner session, capture:

- The question the investor arrived with.
- The first output that taught them something they did not already know.
- Which consequence changed or strengthened their intended action.
- Whether they trusted the saved record enough to revisit or share it.
- What they would use instead if Dawo disappeared.

The strongest early signal is not praise. It is a user bringing a second consequential decision into Dawo without prompting.
