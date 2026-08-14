# Strategy Lab - Adversarial Review

_Status: decision memo. Last updated: 2026-08-03._

_Purpose: pressure-test the proposal to turn Dawo's research program into a strategy-testing product before committing product, regulatory, or infrastructure capacity._

## Decision

Proceed, but narrow the product.

**Dawo Strategy Lab is a portfolio-aware research environment where an individual investor can define an investment rule, understand what the rule would have meant under disclosed assumptions, test whether it survives basic robustness checks, see how it fits their portfolio, and accumulate a sealed forward record.**

It is not a promise to discover alpha, predict returns, optimize a portfolio to a historical maximum, or turn a strategy into trades.

The product bet is attractive because Dawo already has the hard-to-recreate substrate: portfolio look-through, risk analytics, stress testing, historical replay, research workspaces, filing-grounded research, and a research program that treats provenance and forward evidence seriously. The bet is dangerous because a friendly UI can make weak evidence look like certainty. The product must make evidence quality visible and enforceable, not merely add a disclaimer after the result.

## Attack Register

| Attack | What could go wrong | Assessment | Product decision |
|---|---|---|---|
| **Demand is aspirational** | Users say they want to test strategies but actually want ideas, reassurance, or a better contribution decision. A full lab becomes a one-time novelty. | High risk | Start with portfolio fit and "what could break?" questions. Treat arbitrary strategy construction as a later capability, not the wedge. |
| **Positioning drifts** | "Strategy Lab" becomes a retail quant platform, conflicting with Dawo's portfolio-decision positioning and non-goals. | High risk | Use bounded rule blocks and a natural-language strategy profile. No arbitrary code, day-trading signals, or execution. |
| **Backtest theater** | Users optimize inputs until a beautiful historical result appears, then mistake it for evidence. | Critical | Separate diagnostic simulation, walk-forward evidence, and sealed forward evidence. Never rank strategies by return alone. Preserve every run and show failed tests. |
| **Data is not testable** | Restated fundamentals, survivorship, stale estimates, bad corporate actions, unavailable delistings, or impossible fills produce false confidence. | Critical | Every run gets a data manifest and eligibility status. If a strategy cannot be tested point-in-time and cost-realistically, label it "not testable" and route it to forward-only tracking. |
| **Advice and performance exposure** | Personalized strategy outputs, hypothetical performance, or public performance marketing may create investment-adviser, advertising, broker-dealer, or jurisdiction-specific obligations. | Critical | Legal/compliance review before public beta. No individualized trading instructions, execution, copy/follow, public performance leaderboard, or performance marketing based on internal backtests. |
| **LLM becomes an oracle** | Dawo's language layer invents rules, changes definitions between runs, or implies a judgment is a validated signal. | High risk | LLM may translate, extract, compare, and challenge. Deterministic code owns eligibility, calculations, costs, versioning, and result labels. |
| **Complexity overwhelms the ICP** | A serious self-directed investor with 10-40 holdings does not want to learn a quant workbench. | High risk | The default flow starts from a decision question and current portfolio. Advanced controls are progressive disclosure; the first report is one page plus evidence-on-demand. |
| **No recurring value** | The user runs one backtest, sees a chart, and churns. | High risk | Make the recurring product the forward ledger, thesis monitoring, drift review, and contribution decisions. Simulation is an input to an ongoing practice, not the whole product. |
| **Compute and data costs outrun revenue** | Free-form reruns, LLM research, and high-resolution simulations become expensive before willingness to pay is proven. | Medium/high risk | Use a closed grammar, cached datasets, quotas, and asynchronous runs. Do not buy new data vendors until a gated experiment proves demand. |
| **Internal research credibility is overstated** | A promising internal backtest is presented as a product truth despite known measurement and regime limitations. | Critical | Internal research is a source of hypotheses and methods, not a marketing track record. The forward ledger and reproducible manifests arbitrate live claims. |
| **Network incentives arrive too early** | Strategy sharing, creators, followers, and model portfolios turn research output into performance promotion and introduce conflicts. | Critical | Defer the network and marketplace. Private sharing for teams is a later workflow feature, subject to compliance review. |

## Findings That Change the Plan

### 1. The wedge is decision quality, not alpha discovery

"Can I test my strategy?" is a plausible entry question, but it is too broad to define a safe product. The stronger job is:

> "Can I understand what this rule would change in my portfolio, what assumptions it depends on, how it failed in difficult periods, and what evidence would make me change my mind?"

That job is a natural extension of Dawo's existing portfolio intelligence. It also serves the actual recurring behavior: contributions, reviews, thesis updates, and monitoring.

### 2. A blank canvas is the wrong first interface

An open strategy builder maximizes flexibility and maximizes overfitting. The first release should use a small, explicit grammar:

- Universe: current holdings, watchlist, broad eligible universe, or named benchmark.
- Signal blocks: quality, value, momentum, valuation, event, filing change, or user-authored structured rule.
- Portfolio rules: long-only, maximum position, sector limit, turnover limit, cash floor, rebalance cadence.
- Costs: fee, spread/slippage assumption, tax treatment, and liquidity/capacity warning.
- Evaluation: baseline, historical replay, stress scenarios, holdout/walk-forward when the data permits, and forward tracking.

Users can express meaningful strategies without being invited to search an infinite parameter space.

### 3. Evidence needs a product state machine

Every result must have an evidence state that cannot be inferred from a chart:

1. **Draft** - user intent and constraints captured; no result.
2. **Diagnostic** - historical simulation for understanding mechanics; not evidence of future performance.
3. **Walk-forward** - eligible point-in-time data and a predefined evaluation protocol passed; still hypothetical.
4. **Forward tracking** - sealed predictions or target weights are being observed from a known start date.
5. **Matured record** - enough forward observations for a declared evaluation horizon; never an implied guarantee.

The UI should make "not testable" and "failed robustness check" first-class outcomes. A strategy that cannot clear the bar is a useful result.

### 4. The regulator-facing boundary is architectural

Disclosures alone do not make an unsafe workflow safe. The initial product should be designed as an interactive analysis tool for user-directed research, with methodology, assumptions, limitations, universe, selection logic, and hypothetical-outcome language visible at the point of use. The exact treatment depends on Dawo's business model, users, jurisdictions, and communications; counsel must review before public launch.

Relevant primary references include [SEC Rule 206(4)-1](https://www.law.cornell.edu/cfr/text/17/275.206%284%29-1), the [SEC marketing compliance FAQ](https://www.sec.gov/rules-regulations/staff-guidance/division-investment-management-frequently-asked-questions/marketing-compliance-frequently-asked-questions), and [FINRA Rule 2210](https://www.finra.org/finramanual/rules/r2210/). This memo is product guidance, not legal advice.

The following are out of scope until separately reviewed:

- personalized "buy/sell now" instructions generated from a strategy result;
- automated or one-click trade execution;
- public strategy performance pages, rankings, or leaderboards;
- copy/follow features or creator compensation based on investment results;
- marketing claims based on internal backtests or short forward samples;
- recommendations that depend on a user's tax, liquidity, or financial situation without the required product and legal posture.

### 5. The trust moat is the ledger, not the chart

Dawo's strongest defensible asset is a verifiable research record: immutable strategy definitions, as-of data manifests, code/model versions, assumptions, failed runs, and forward observations. A chart is easy to copy. A clean provenance chain that shows what was known when is not.

This also resolves a tension in the research program: the deterministic spine can be a development baseline, while the forward ledger remains the arbiter for any live edge or public claim. Strategy Lab should expose that discipline to users without exposing internal research as a promise.

## Revised Strategic Commitments

**We will:**

- make Strategy Lab a gated extension of portfolio intelligence;
- start with a concierge/private beta and a bounded strategy grammar;
- show portfolio fit, downside, concentration, turnover, costs, and failure modes before return summaries;
- preserve every run, including reruns and rejected variants;
- use the LLM for language, extraction, comparison, and challenge, while deterministic code owns math and evidence labels;
- build forward tracking before making any performance-oriented claim;
- measure whether users make clearer decisions and maintain a process, not whether Dawo "beats the market."

**We will not:**

- build an arbitrary Python/Pine strategy compiler in the first product;
- promise alpha or optimize for a headline Sharpe;
- let users treat an LLM opinion as a historical signal without a defined data protocol;
- make Strategy Lab a new pricing tier before willingness to pay is demonstrated;
- add a strategy marketplace, social feed, copy trading, or execution layer as a growth shortcut.

## Gates and Kill Criteria

Do not move from private beta to public Pro availability until all of the following are true:

- at least 15 target users complete a strategy report and at least 8 return to review or modify it;
- at least 50% of completed reports produce a decision, saved rule, monitoring event, or explicit "no action" outcome;
- at least 90% of sampled runs have a complete, inspectable data and assumption manifest;
- zero unresolved critical calculation, provenance, or disclosure defects remain;
- users can correctly distinguish diagnostic simulation from forward evidence in usability testing;
- compute cost per completed run is compatible with the proposed Pro price and quota;
- compliance counsel approves the interaction, disclosures, storage, and launch communications.

Kill or pause the bet if, after two scoped experiments, users mostly request stock ideas rather than strategy evaluation, repeat use is weak, evidence labels are misunderstood, or the product requires open-ended flexibility to create value. In that case, keep the infrastructure as an internal research and portfolio-risk workbench rather than forcing a standalone lab product.

## Bottom Line

Strategy Lab is a credible product option, but only as **Dawo's evidence-aware decision lab**. The plan should optimize for clarity, robustness, and a growing forward record. If it optimizes for the number of knobs, backtest return, or strategy sharing, it will become exactly the kind of product Dawo's research program has learned to distrust.
