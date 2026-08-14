# Dawo Strategy Lab - Product Plan

_Status: revised after adversarial review. Last updated: 2026-08-03._

## 1. Product North Star

Strategy Lab helps an individual investor answer four questions about an investment rule:

1. What exactly does the rule mean?
2. How would it interact with my current portfolio and constraints?
3. Where does it fail, and which assumptions are carrying the result?
4. What forward evidence would justify keeping, changing, or abandoning it?

The product is successful when a user can explain the rule, see its tradeoffs, make a deliberate portfolio decision, and revisit that decision as evidence changes. It is not successful merely because a historical simulation has a high return or Sharpe ratio.

## 2. Positioning

**Dawo Strategy Lab: test an investing process against your portfolio, its failure modes, and reality over time.**

The lab is a new working surface inside Dawo's existing portfolio intelligence product. It extends Dawo from "what do I own and what needs attention?" to "what would this process change, what could break, and how do I learn from it?"

It is explicitly not:

- a broker or execution system;
- a day-trading or technical-signal product;
- a code-first quant platform;
- an alpha guarantee or personalized financial-advice service;
- a public strategy marketplace, social feed, leaderboard, or copy-trading network.

## 3. Target User and Entry Moments

The first user is the existing serious self-directed investor: roughly 10-40 holdings, long-only or moderately active, comfortable with spreadsheets, and motivated by better decisions rather than constant trading.

The product should enter through real decisions:

- "Should I make this factor tilt in my portfolio?"
- "Would this rule reduce my concentration or simply add another version of the same risk?"
- "What would have happened if I followed this process through difficult periods?"
- "What evidence should make me change my mind?"
- "Should I keep contributing to the current plan?"

Do not lead with "beat the market," "find winning stocks," or "build an algorithm."

## 4. Product Contract

Every Strategy Lab report must answer, in this order:

1. **Question** - the user's decision and intended horizon.
2. **Strategy definition** - universe, signals, filters, weighting, rebalance, constraints, cash, costs, and tax assumptions.
3. **Portfolio fit** - overlap, concentration, factor exposure, sector/geography shifts, drawdown sensitivity, turnover, liquidity, and contribution impact.
4. **What was tested** - dataset, as-of policy, sample period, benchmark, implementation assumptions, and unavailable inputs.
5. **Results** - returns and risk metrics only with the evidence state and uncertainty attached.
6. **Failure modes** - regimes, names, assumptions, or implementation constraints that drive weakness.
7. **Robustness** - stress, reasonable parameter perturbations, baseline comparison, and holdout/walk-forward status where eligible.
8. **Forward plan** - what is sealed, what will be monitored, and what would falsify the thesis.
9. **Decision** - adopt as a paper rule, modify, monitor, or reject; "no action" is valid.

The first screen should be one readable decision summary. Detailed calculations, citations, data manifests, and run history remain one interaction away.

## 5. Version One Strategy Grammar

The initial builder is a constrained form backed by a versioned JSON schema. Natural language can populate a draft, but the user must confirm the structured definition before evaluation.

| Dimension | Version-one choices |
|---|---|
| Universe | Current portfolio, watchlist, named benchmark, eligible Dawo universe |
| Signal blocks | Quality, value, momentum, valuation, event, filing change, or user-authored structured rule |
| Direction | Long-only, cash-aware long-only, or comparison-only |
| Weighting | Equal, cap-aware, score-weighted, or user-specified caps/floors |
| Constraints | Position cap, sector cap, turnover cap, minimum liquidity, cash floor |
| Rebalance | Monthly, quarterly, event-driven review, or manual review |
| Costs | Fee, spread/slippage, turnover cost, and optional tax assumption |
| Evaluation | Baseline, historical replay, stress scenarios, walk-forward if eligible, forward ledger |

Free-form code, intraday optimization, leverage, shorting, options, and live execution are not version-one requirements. They may be evaluated later as separate products with separate data, operational, and compliance reviews.

## 6. Evidence Model

The lab uses an immutable evidence state rather than a single "confidence" number:

| State | Meaning | User-facing language |
|---|---|---|
| Draft | Rule is being defined | "Not evaluated" |
| Diagnostic | Historical mechanics were replayed, but the protocol is not sufficient for evidence | "Useful for understanding; not a forecast" |
| Walk-forward | Point-in-time inputs, predefined splits, and the validation protocol passed | "Historical evidence under stated assumptions" |
| Forward tracking | Target weights or predictions were sealed from a known date and are being resolved | "Ongoing paper observation; not actual performance" |
| Matured record | The declared horizon has enough observations to evaluate | "Observed paper record; limitations still apply" |
| Not testable | Required history, point-in-time data, costs, or liquidity is unavailable | "Forward-only or unavailable" |

The UI must show failed tests, not only passing tests. Reruns are new immutable experiment versions. A result cannot be overwritten by a more favorable run.

## 7. System Design

### 7.1 Pipeline

```text
User question
  -> structured strategy definition
  -> eligibility and data-quality gate
  -> deterministic simulation / replay
  -> portfolio-fit and risk analysis
  -> robustness and stress checks
  -> evidence state + immutable run manifest
  -> sealed forward ledger
  -> monitoring and decision review
```

The LLM can draft the definition, explain calculations, summarize filings, compare variants, and generate adversarial questions. It cannot silently change the universe, calculate performance, choose a favorable period, or assign an evidence state.

### 7.2 Core objects

The initial backend should introduce explicit, versioned objects rather than burying Strategy Lab state in chat or workspace blobs:

- `strategy_definitions`: owner, name, question, status, jurisdiction, disclosure version;
- `strategy_versions`: normalized rule JSON, parent version, user confirmation, created-at;
- `strategy_experiments`: requested evaluation, status, error state, result reference;
- `strategy_run_manifests`: dataset versions, as-of cutoff, universe, benchmark, code/model versions, cost assumptions, and checksums;
- `strategy_results`: deterministic metrics, scenario outputs, portfolio-fit deltas, and evidence state;
- `strategy_forward_tracks`: sealed target weights/predictions, start timestamp, benchmark, resolution horizon, and status;
- `strategy_forward_events`: observations, thesis changes, user annotations, and falsification events.

Existing portfolio strategy, stress-test, Monte Carlo, historical-replay, research-workspace, thesis, and track-along primitives should be reused where their assumptions meet the manifest standard. The lab should not expose an endpoint until its data contract and evidence state are explicit.

### 7.3 Data and calculation rules

- Point-in-time fundamentals and estimates only when the source supports a defensible vintage policy.
- Survivorship-free universe where historical selection is claimed.
- Corporate actions, delistings, dividends, spreads, slippage, fees, turnover, and liquidity disclosed or modeled.
- No price or outcome information may leak into a historical rule definition.
- Model-generated judgments require cutoff-matched evaluation or forward-only treatment.
- Baselines are fixed before the result is shown.
- Metrics are shown with sample size, period, regime coverage, drawdown, turnover, and uncertainty; headline return is never sufficient.
- Missing or low-quality inputs reduce the evidence state instead of being silently imputed.

## 8. User Experience

### Surface A - Strategy Desk

Entry points: "test a process," "compare a tilt," or a portfolio-aware suggestion from existing analysis. The user writes a question, selects a starting template, and confirms the structured rule.

### Surface B - Fit and Failure Report

The report leads with portfolio consequences and failure modes. Charts are subordinate to the decision. Every chart can reveal assumptions, source dates, and the exact run version.

### Surface C - Variant Compare

Users can compare a small number of intentional variants: for example, monthly versus quarterly rebalance or a 5% versus 10% position cap. The product records why the variant exists and warns when repeated changes are becoming search rather than analysis.

### Surface D - Forward Lab

The user seals a paper strategy with target weights or predictions, benchmark, costs, review cadence, and falsifiers. Dawo monitors the record and brings the user back for a scheduled review. This is the recurring value loop.

### Surface E - Evidence Drawer

The user can inspect data sources, as-of dates, methodology, assumptions, limitations, failed checks, and prior versions. The drawer is part of the product, not a legal footer.

## 9. Delivery Sequence

### Phase 0 - Demand and compliance proof, 1-2 weeks

**Goal:** verify that the job is real and the intended interaction can be described safely.

- Interview 10-15 existing or target ICP users around real portfolio decisions.
- Run a concierge workflow using current portfolio analytics and replay endpoints.
- Test "fit and failure" language against "backtest" language.
- Define the supported strategy grammar and unsupported requests.
- Obtain counsel review of the proposed user flow, disclosures, data retention, and launch language.

**Exit gate:** at least five users complete a report and articulate a decision they would make differently. Otherwise keep this as an internal workbench.

### Phase 1 - Internal Strategy Lab foundation, 2-4 weeks

**Goal:** make every run reproducible before exposing it to users.

- Add strategy definition/version/run-manifest schemas.
- Normalize current strategy, stress, Monte Carlo, and historical replay outputs behind a common result contract.
- Add evidence-state labels, data-quality failures, cost assumptions, and immutable run history.
- Build the first report from current portfolio context and existing workspaces.
- Add tests for leakage, as-of behavior, cost application, repeated-run immutability, and permission boundaries.

**Exit gate:** sampled runs reproduce from their manifest and no calculation or provenance defect remains open.

### Phase 2 - Private beta, 4-8 weeks

**Goal:** test whether bounded strategy evaluation creates repeated value.

- Release a small set of templates and closed rule blocks.
- Add portfolio-fit, stress, baseline, and limited variant comparison.
- Include "not testable" and "failed robustness" outcomes in the primary UI.
- Instrument report completion, user edits, saved rules, decisions, and misunderstanding of evidence states.
- Keep the feature invite-only, quota-controlled, and free of public performance sharing.

**Exit gate:** the adoption and trust criteria in the adversarial review are met; compute cost and support burden are acceptable.

### Phase 3 - Forward Lab, 6-10 weeks

**Goal:** turn a one-time simulation into an honest learning loop.

- Seal target weights/predictions with an anchor timestamp and digest.
- Mark daily or weekly observations with benchmark, costs, and implementation notes.
- Add thesis-change and falsification events.
- Add scheduled 30/90/180-day review prompts, without presenting immature records as evidence of skill.
- Expose track records privately to the owner; no public rankings.

**Exit gate:** forward records are complete, immutable, and clearly distinguished from actual managed performance.

### Phase 4 - Pro availability, demand-gated

**Goal:** make the validated workflow part of Dawo Pro.

- Add a Strategy Lab tab or entry point to the existing analysis surface.
- Keep Starter at a read-only teaser or one methodology-only example; do not monetize raw backtest excitement.
- Include quotas based on compute and data cost, not artificial result scarcity.
- Publish methodology and limitations before broad promotion.

**Exit gate:** retention and decision-quality behavior justify inclusion in Pro at the existing price. Pricing changes require evidence, not roadmap enthusiasm.

### Phase 5 - Team research workflow, 6-12 months after proof

**Goal:** extend the same evidence system to boutique fund-manager teams.

- Shared private strategy definitions and review history.
- Role-based access, audit trail, client-ready methodology exports, and multi-portfolio fit.
- Separate compliance and performance-reporting review.

This phase does not imply a public marketplace or investor capital-raising network. Those are separate products with separate regulatory prerequisites.

## 10. Measurement

### North-star behavior

The user returns to a strategy to review evidence, updates a rule for a stated reason, or explicitly rejects it and understands why.

### Leading metrics

- Strategy report completion rate.
- Time from question to a confirmed structured definition.
- Percentage of users who inspect at least one assumption or failure mode.
- Saved strategy or forward-track rate.
- 30/90-day review rate.
- Percentage of reports producing a clear decision or "no action."
- Evidence-state comprehension in usability tests.

### Guardrails

- Calculation, data lineage, or permission defects.
- Percentage of runs lacking a complete manifest.
- Percentage of users misunderstanding diagnostic results as forecasts.
- LLM cost and total compute cost per completed run.
- Support contacts and refund/churn rate attributable to misleading results.
- Any public or in-product claim that cannot be reproduced from the stored manifest.

Do not use backtest return, Sharpe, or user trading activity as the north-star metric.

## 11. Pricing and Go-to-Market

Strategy Lab starts as a Pro capability, not a new tier. Existing Dawo Pro pricing is the experiment. The first commercial question is whether a better decision and ongoing forward review improve activation and retention enough to support the current subscription.

Use founder-led distribution through portfolio-review users, research workspaces, and educational material about process discipline. Demonstrate a complete report with assumptions and failure modes. Do not advertise "outperformance," "winning strategies," or an internal track record based on backtests.

Only consider a higher-priced strategy or team tier after private evidence shows:

- repeated use;
- measurable workflow value;
- stable compute economics;
- clear demand for collaboration, auditability, or multi-portfolio work;
- completed legal/compliance review for the new communication and user type.

## 12. Dependencies and Risks

- **Data:** point-in-time, survivorship-free, corporate-action-aware datasets and explicit vendor licenses.
- **Research:** the frozen deterministic spine is a baseline, not a promise; LLM judgments need separate validation.
- **Engineering:** asynchronous jobs, result caching, immutable manifests, quotas, and reproducible calculation versions.
- **UX:** progressive disclosure, evidence-state comprehension, and accessible chart/table alternatives.
- **Compliance:** adviser status, advertising, hypothetical performance, suitability, privacy, retention, and jurisdictional scope.
- **Operations:** cost monitoring, run failures, stale data, and a process for correcting methodology without rewriting history.

## 13. Launch Checklist

- [ ] Strategy definition schema and versioning reviewed.
- [ ] Data eligibility and "not testable" rules implemented.
- [ ] Run manifest stores all inputs, assumptions, versions, and checksums.
- [ ] Historical results are labeled hypothetical and diagnostic/evidence state is visible.
- [ ] Costs, turnover, liquidity, taxes, and benchmark assumptions are visible where applicable.
- [ ] Failed checks and prior variants are preserved.
- [ ] Forward target weights/predictions are write-once and permission-scoped.
- [ ] LLM cannot calculate or relabel deterministic results.
- [ ] Privacy, deletion, export, and retention behavior is defined.
- [ ] Counsel approves product flow and launch communications.
- [ ] Private-beta demand, comprehension, and compute gates pass.
