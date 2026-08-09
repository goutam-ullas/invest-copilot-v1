# Feasibility — 1–3 year prediction engines: macro regime, themes, sector trends, and the priced-in-gap strategy layer

**Written 2026-08-06.** Research deliverable only — no code was changed.
Grounded in three very-thorough read-only inventories of this repo (macro
machinery; theme + sector machinery; expectations-inversion machinery), the
program's own preregistered ledger (614 macro tests + the XE measurement
docs), and web-verified external evidence. Every in-house number cites its
ledger doc; external claims carry sources.

---

## 0. Executive summary (plain language)

**Question:** can we build engines that predict, at 1–3 year horizons,
(a) the macro regime, (b) themes and how they play out, (c) sector-specific
trends — and then (d) find the sectors and stocks that have NOT priced in
the predicted trend?

**Answer: yes to all four — but only in specific forms, with a build order
dictated by what can be validated rather than by causal intuition.**

1. **Sector trends (S1) — most feasible, build first.** A deterministic
   industry fundamental-trajectory model (1–3y revenue growth, margin
   direction) is historically validatable TODAY on ~30 years of
   point-in-time, survivorship-free fundamentals, against a ready-made
   cohort base-rate null. Separately, the repo already generates genuine 3y
   forward industry claims quarterly (`industry_outlook`) that nothing
   resolves — sealing them into a scored ledger converts running LLM
   narrative into a measurable forward track at near-zero cost.
2. **The priced-in gap layer (P1) — the strategy capstone, build second.**
   Invert price into the market-implied trajectory (machinery exists),
   compare against the S1-predicted trajectory, select where the gap is
   large — including the branch-conditional read: WHICH theme thesis is the
   market pricing, and does the evidence track disagree. Every prior gap
   signal died because it gapped against trailing growth (which collapses
   into the value factor — measured); gapping against a VALIDATED forward
   trajectory is the new content. P1 is admissible historically but only
   AFTER S1 clears its gate.
3. **Macro regime (M1) — feasible only as calibrated probabilities.**
   Horizon-indexed claims (P(recession within 12/24/36m) per economy,
   year+2 GDP/CPI quantiles) scored against climatology. Deterministic
   claim rules can be calibrated historically (NBER/JST); the forward
   record accrues cross-country. Deterministic regime CALLS and
   regime-timing alpha are structurally unvalidatable — the program has
   already measured this.
4. **Themes (T1) — feasible as branch-structured claims plus
   fundamentals, never as return prediction.** Each theme is represented
   as 2–4 competing theses (e.g., AI: inference-supercycle vs
   capex-bubble), each with dated falsifiable milestones, per-branch
   industry-cascade deltas, and probabilities that update as milestones
   resolve. Theme-basket FUNDAMENTALS resolve deterministically; theme
   RETURNS post-emergence are structurally poisoned (external evidence:
   specialized ETFs −6%/yr for five years after launch). Selection skill
   is already sealed in the forward ledger (first kill read 2028-01-27) —
   not duplicated here.

Causally, themes sit UPSTREAM of sectors (GLP-1 → pharma/food-bev/medtech;
AI → semis/software/utilities/datacenter REITs/energy) and the architecture
reflects that. The BUILD order (S1 → P1 → M1 → T1) is different because
validation admissibility, not causal primacy, is the binding constraint:
deterministic models validate on history; LLM-authored claims validate
forward-only.

All four engines feed downstream engines as priors, covariates, and
scenario tilts through hooks that already exist. Nothing becomes a trading
signal without its own admission prereg.

---

## 1. The feasibility frame

Four measured constraints define what "1–3y prediction" can honestly mean
here:

**F1 — The validation clock is the binding constraint, not model quality.**
1–3y outcomes give ~0.3–1 independent observations per year per subject. A
design validated purely in the time dimension needs decades — the house
power audit put cycle-timing-as-alpha at ~150–190 years of required ledger
(`prereg-cycle-state-covariates-v1.md`; the ~11 independent US cycles since
1950). Feasible designs buy sample from the CROSS-SECTION (countries ×
themes × industries × claim types) and from intermediate outcomes
(fundamentals, milestones, macro variables) that resolve faster than
returns and chain into already-validated reaction links.

**F2 — Point forecasts at 1–3y are dishonest; calibrated distributions are
achievable and scoreable.** In-house: the WEO surprise panel needs
[−1.9, +1.3]pp bands for 80% GDP coverage; Dalio's published 10y ranges hit
0/20 — while his POINT structure scored OOS cross-country Pearson 0.65 /
MAE 1.35pp (`result-dalio-template-validation-v1.md` T5). Slow STRUCTURAL
cross-sectional differentiation is forecastable; calibrated bands are the
honest wrapper. External (web-verified 2026-08-06): GDP point-forecast
skill ≈ 0 beyond ~4 quarters vs naive baselines, and long-horizon forecasts
are upward-biased AND overconfident (CEPR/VoxEU, "The accuracy of long-term
growth forecasts by economics researchers"; SPF horizon studies).

**F3 — Prediction ≠ tradability.** 614 preregistered in-house tests
(`result-macro-pattern-mining-v1.md`, `result-macro-unpriced-leading-v1.md`,
`result-country-cycle-pod-v1.md`): published levels are priced;
cross-country flow information is absorbed by consensus within one vintage
cycle; the tradable content concentrates at consensus-update events — the
one banked positive is revision-reaction (`result-macro-revision-pod-v1.md`,
stale-placebo-verified). Prediction engines therefore inform downstream
engines as priors/covariates/tilts; signal admission is a separate,
per-signal prereg.

**F4 — LLM judgment cannot be backtested; deterministic models can.**
Cutoff lookahead is measured (PIT∩Oracle overlap 0.43–0.54 on Sonnet; PIT
prompting cosmetic — `multibagger-llm-analyst` line of work,
`cutoff_leakage_diagnostic.py` is the standing guardrail). LLM-authored
claims accrue forward-only behind process gates; deterministic models
validate on the historical panel. This asymmetry — not causal structure —
drives the build order.

**F5 — Theme returns post-emergence are structurally poisoned.** External,
web-verified: specialized/thematic ETFs underperform ~−6%/yr in the first
five years post-launch, −3.1%/yr risk-adjusted after fees, driven by
launch-at-peak-hype overvaluation (Ben-David, Franzoni, Kim, Moussawi,
"Competition for Attention in the ETF Space," Review of Financial Studies).
Consistent in-house: the emergence-detector return backtest was
INCONCLUSIVE with rising-text themes UNDERPERFORMING (beta swamp, text lags
price — `theme-comprehension-surface-and-emergence-detector.md`). The
predictable theme objects are FUNDAMENTALS and hype-phase position, not
returns.

---

## 2. What exists today (inventory synthesis)

Three read-only inventory sweeps (2026-08-06) established the current
state. Full reports live in the session record; the load-bearing findings:

### 2.1 Macro (nothing predicts forward today)

- `macro_cycle_state.py` (7 governed modules × 5 regions) is strictly
  CONTEMPORANEOUS classification; its governance rejects historical anchors
  by design ("historical PIT is not authorized") and nothing ever writes
  `governance_status='accepted'`, so the sanctioned read path returns
  nothing — the one live consumer (`combined_book._mo_overlay_state`)
  bypasses it deliberately.
- `macro_regime_transitions` is `(from, to, count, prob)` with NO time
  dimension; every base rate in `macro_base_rates` is hardcoded to 12
  months; `macro_regime_outcomes` and `macro_tail_risk` top out at 12m.
- The only own-model forward object is an Estrella-Mishkin curve→recession
  logistic in `macro_history.py` — in-sample accuracy only, no OOS, no
  prereg, not in docs/forecasting.
- The only SCORED own-claim track is `macro_prob_claims`
  (next-calendar-year GDP/CPI quantile claims, ≤25/month, CRPS +
  climatology baseline, first resolution ~Q1 2028, readout floor ≥40
  resolved per subject, coverage acceptance band [70, 90]% — all frozen in
  `prereg-macro-prob-claims-v1.md`).
- Reusable: write-once content-hashed claim sealing; quantile CRPS /
  pinball / Brier + the climatology-baseline pattern; manifest-seal input
  attestation; `macro_base_rates` as a generic condition→probability store
  (extends trivially to `_24m`/`_36m` conditions); `macro_regime_episodes`
  durations (raw material for hazards); the non-circular NBER `USREC`
  ground-truth pipeline; the vintage-PIT WEO panel; the JST 150-year
  country-cluster harness.

### 2.2 Themes (right shapes, no resolution)

- `theme_cascade` (quarterly Sonnet): theme → industry × hop_distance ×
  direction × magnitude, WITH `time_horizon_months` and `maturity` — the
  right claim shape, zero outcome resolution, vintages accrue unread.
- `theme_engine` (shipped surface): pure-play / second-order /
  already-crowded / falsifiers behind a MEASURED two-stage verification
  gate (5.3% hallucination and 15.8% mechanism-wrong caught and hidden in
  the live prod run).
- `theme_forward_ledger` — SEALED 2026-07-28: 10 durable themes, four
  baskets each, K=30 seeded random controls drawn from LLM-independent
  within-industry peer pools, horizons 18mo/3y/5y, PRIMARY =
  selection-edge vs the random-basket mean, pre-committed KILL at 18
  months (2028-01-27) if selection edge and second-order-minus-crowded are
  both non-positive (`theme-forward-ledger-preregistration.md`).
- `theme_emergence_detector` — deterministic, cutoff-safe filing-text
  diffusion (mention-fraction with a min-corpus refuse-to-run gate);
  return backtest INCONCLUSIVE (3 anchors, single regime, beta swamp).
- No theme eval exists in `app/evals/`; the theme track never touches the
  fund's admission machinery.

### 2.3 Sector (the strongest substrate in the repo)

- `industry_outlook` already emits per-industry `demand_growth_12m`,
  **`demand_growth_3y`**, `supply_growth_3y`, `demand_supply_balance`,
  `pricing_power`, `margin_direction`, `variant_vs_consensus`, demand/
  margin composition, catalysts to 36m, `confidence_score` — a genuine 3y
  forward claim, quarterly. **Nothing resolves it** (prod: 35 rows, ONE
  as_of_date). This is the single largest structural gap and the cheapest
  conversion: seal the claims, score at maturity.
- Historical validation substrate: `sharadar_sf1` — 1.55M rows, 17,801
  tickers, 1992→2026, `datekey` = SEC filing date, as-reported dims only,
  69% of `sharadar_tickers` delisted ⇒ genuine PIT + survivorship-free ~30y
  panel. `base_rate_cohorts` — 26,194 cells of realized forward
  `rev_cagr` / `margin_delta` / `roic_fade` / `multiple_fade` /
  `fwd_rel_return` at horizons 1/3/5/10y, sector-conditioned, PIT-vintaged
  (`source='xbrl@YYYY-MM-DD'`) — a ready-made null control. Precedent
  panels already built and published in
  `economic-constraints-program-v1.md`: 79,012 firm-year margin panel
  2005–2025 (margins are STICKY, not mean-reverting), 41,164
  firm-vs-industry-pool 5y CAGR observations, a 132-industry in-sample →
  out-of-sample margin-ceiling test.
- Consumption hooks are LIVE:
  `assumptions_researcher._lookup_industry_growth_anchor` (default ON)
  already prefers `industry_outlook.demand_growth_3y` as the DCF
  terminal-growth anchor; `base_rate_engine.get_prior` shrinks every
  forward driver toward sector-conditioned empirical priors;
  `scenario_prior` has an explicitly open sector-growth socket;
  `top_down_briefing` injects macro/industry/sector/themes into the Lead
  Analyst.
- Known constraints, all quantified: sector labels are current-only (mild
  non-PIT, disclosed); `consensus_estimates` is NOT vintaged before
  2026-03-23 and pre-2026 vintages are permanently unbackfillable (FMP
  endpoints 404) ⇒ "vs street" cannot be backtested; `fx_rates` is empty ⇒
  USD-only pools; taxonomy degeneracy (AAPL = 99.3% of its industry pool —
  mitigations: n≥20, max-firm-share ≤0.5, SIC-2 fallback with SD
  inflation). Sector RETURN prediction has already failed admission on a
  measured number (`macro_rotation` LOO −0.006 vs the +0.05 bar,
  `result-macro-rotation-loo-v1.md`), and the industry demand→return gate
  chain is a documented null (P2 FALSIFIED; demand-change contrarian and
  capped ~0.01; `structured-real-economy-engine-program` line).

### 2.4 Expectations inversion ("what is priced in")

- The inversion kernel exists and is serious:
  `expectations_inversion.py` solves {g0, fade, terminal margin, ramp} to
  match spot, PIT-threaded, with cohort-prior regularization;
  `implied_frontier.py` expresses the priced-in trajectory as a SET
  (median feasible span 16.9pp ⇒ gaps must be stated against ranges).
  The gap primitive exists: reprice ANY reference trajectory through the
  SAME kernel and compare to spot (`xe_fixc_outcome_panel`,
  `assumption_formation.reprice_cagr`, `build_pit_kernel` — repaired
  2026-08-02, byte-faithful to prod).
- A 794-cell historical panel exists (`xe_iter_context`: 96 symbols × 9
  annual anchors 2017–2025, realized 180d/365d on every cell) — but it is
  a 2026-frozen mega-cap list back-run, measured to inflate IC 2.7× at
  matched size; new measurement must use the anchor-time survivorship-free
  collection pattern (`xe_implied_bar_ic.collect(top_n=500)`).
- **Why every prior gap signal died — measured**
  (`implied-bar-ic-results.md`, `fixc-repair-panel-retest-results.md`):
  gapping against TRAILING growth collapses into the value factor.
  Implied growth ρ = −0.53 to quality-value, +0.30 to momentum; the
  implied bar's orth-IC at the QV+momentum rung (+0.079) sits inside the
  re-measured null floor (+0.056); `value_gap` at that rung is −0.018 ≈ 0;
  the fix-C delta lost 71% under the same controls. Standing product
  verdict: stop surfacing the implied bar / value gap as a valuation read.
- **The one positive precedent** is Track-1 assumption formation — an LLM
  forms a FORWARD trajectory given the market bar, the same kernel
  reprices it: orth-IC 0.105@270d / 0.123@365d surviving QV+momentum+
  LayerA (0.1055) — but weak long/short t (0.54 vs holistic 2.24), ~27
  names, model-dependent, forward-only; its sealed 3-arm ledger is
  accruing (kill 2027-07). Lesson: IC lift alone did not survive into a
  book; any gap program must declare a book-level read.
- Kernel defects that gate cross-sectional trust: ~−24pp model-side LEVEL
  bias, sector-structured (Industrials −46.3%, Energy +5.4%,
  `lead-analyst-remediation-plan-v1.md`); ten UNDERIVED per-sector
  exit-multiple constants (`XE_FV_EXIT_MULT_SCALE_BY_SECTOR`, the one
  unclosed DO item — any cross-sector rank currently ranks these
  constants); the g0 prior too wide to regularize (median σ 0.424) and
  tightening it is a measured trap; an unexplained high-implied tail (PANW
  44.5%, AVGO 36.4% implied growth — recorded as unjustifiable by any
  assumption set); Financials/Real Estate not invertible at all; and the
  naive `forward_model._reverse_dcf` that the Lead Analyst tool serves is
  the UN-repaired kernel — a gap layer must never read from it.
- **No sector-level inversion of any kind exists** — the sector leg of the
  priced-in read is net-new (index-level implied-ERP inversion exists as
  precedent; `sector_conditioner` is price-extension, not implied
  fundamentals).

---

## 3. Verdicts

### (a) Macro regime at 1–3y — FEASIBLE only as calibrated probabilities

**Feasible:** a horizon-indexed probabilistic claims engine —
P(recession within 12/24/36m) per economy; GDP/CPI quantile claims extended
to target-year+2; regime-conditional outcome DISTRIBUTIONS extended to
24/36m — with the deterministic claim rules calibrated HISTORICALLY
(admissible: NBER/JST ground truth, no LLM in the loop) and the forward
record accruing cross-country.

**Not feasible, permanently:** deterministic regime CALLS at 1–3y with a
validated accuracy claim (2–4 distinct phase values per 3y window; ~11
independent cycles since 1950), and regime-timing ALPHA (the levels
formulation is already rejected twice: `country_cycle:v1` REJECT and
544/576 mining nulls). Best measured crisis discrimination is AUC 0.62
[0.58–0.67] — real, covariate-grade, far below any signal bar.

### (b) Themes at 1–3y — FEASIBLE as branch-structured claims + fundamentals

**Feasible:** (i) representing each theme as competing branch theses with
dated falsifiable milestones and per-branch industry-cascade deltas, with
branch probabilities updated on milestone resolution (a Brier calibration
record on existing claims machinery); (ii) theme FUNDAMENTAL-trajectory
claims (basket revenue growth vs control-universe growth at 1/2/3y, margin
trajectory) resolved deterministically against `sharadar_sf1`; (iii) a
deterministic hype-phase/crowding state (valuation spreads, capex→revenue
conversion, diffusion position) — historically backtestable NOW.

**Not feasible:** theme return prediction (F5; the emergence backtest's
rising-text themes UNDERPERFORMED), and any historical LLM theme-selection
backtest (F4). Selection skill is already sealed and arbitrated at
2028-01-27 — this program must not duplicate or contaminate it.

### (c) Sector trends at 1–3y — MOST FEASIBLE; build first

**Feasible:** a deterministic industry/sector fundamental-trajectory model
(1–3y revenue growth vs industry pool, margin direction) validated
historically on the PIT survivorship-free panel against the cohort
base-rate null — plus the near-free conversion of `industry_outlook`'s
existing quarterly 3y claims into a sealed, scored forward ledger.
In-house priors already measured in the model's favor: margin stickiness,
industry-pool persistence, OOS-stable margin ceilings.

**Not feasible:** sector RETURN prediction as a signal (adjudicated:
`macro_rotation` failed admission on a measured number; the demand→return
gate chain is null). Returns stay covariate-only.

### (d) The priced-in gap layer — FEASIBLE; the strategy capstone

The user's proposed architecture — predict the 1–3y trend, invert prices to
see what is discounted, select sectors/stocks where the trend is NOT priced
— is the expectations-investing formulation of the house's own first
principle (returns price the surprise vs the discounted). It has three
structural advantages over the macro version of "not priced in" (which
died 38/38): price-implied expectations ARE historically reconstructible
(prices are vintaged; consensus is not); the cross-section is hundreds to
thousands of names × ~20+ years rather than 22 countries × 33 events; and
the trend engines supply the validated "our view" leg whose absence
demonstrably killed every prior gap signal.

**The load-bearing dependency:** P1's differentiated claim is the gap vs a
VALIDATED forward trajectory. Run before S1 clears its historical gate, P1
is a re-run of the measured null (§2.4). Hence the build order.

---

## 4. Architecture: causal flow vs build order

**Causal/data flow (user-corrected, 2026-08-06):**

```
M1 macro-regime priors
        │
        ▼
T1 theme branch scenarios  ──►  cascade graph (theme → industry × hop ×
        │                        sign × magnitude — theme_cascade shape)
        │                                   │
        ▼                                   ▼
S1 industry trajectory  =  deterministic BASELINE (cycle, rate/credit
        │                  sensitivities, cohort base rates)
        │                  + THEME-SHOCK OVERLAY (branch-weighted cascade)
        │                  + idiosyncratic industry structure
        ▼
P1 priced-in gap  =  S1 trajectory − market-implied trajectory
        │            (+ branch-conditional read: WHICH thesis is priced)
        ▼
downstream: sector tilts, name selection, LA priors, scenario weights
```

Themes sit upstream of sectors: GLP-1 → pharma (+, hop-1), food/beverage
(−, hop-2), medtech (mixed); AI → semis, software, utilities, datacenter
REITs, energy. The cascade graph already encodes this shape.

**Build order is different — S1 → P1 → M1 → T1 — because validation
admissibility (F4), not causal primacy, binds:** the deterministic sector
baseline and the deterministic theme states (diffusion, capex-conversion,
crowding) validate on history NOW; LLM-authored theme branches and
macro-claim calibration accrue forward. T1's deterministic state variables
are pulled forward into the historical program alongside S1.

---

## 5. Program designs (prereg-ready)

### S1 — Sector/industry fundamental-trajectory engine

**Objects predicted** (per industry, quarterly anchors): next-1y and
next-3y industry-pool revenue growth (USD, listed-US pool); median-firm
revenue growth vs pool; margin direction (expand/flat/contract) and
magnitude band; each as a calibrated distribution, not a point.

**Model:** deterministic first — persistence + mean-reversion structure
from the measured panels (margin stickiness; pool-growth persistence),
rate/credit sensitivities (`macro_sensitivity` betas aggregated), cohort
base rates as the shrinkage target. NO LLM in the validated leg.

**Historical validation (admissible today):** anchors 2005–2025 quarterly;
train ≤2015-12, verify 2016+ (two axes: time + industry halves,
sort-and-alternate); cross-section ~130 industries passing the taxonomy
guards (n_firms ≥ 20, max-firm-share ≤ 0.5, SIC-2 fallback with SD
inflation); outcomes from `sharadar_sf1` (PIT, survivorship-free);
**null control = the `base_rate_cohorts` cohort mean/distribution** — the
engine graduates per-object only if it beats the base rate OOS on CRPS
and directional accuracy with block-bootstrap inference and family-wide
FDR. Effect floors and the achieved-MDE report follow the
macro-pattern-mining-v1 conventions.

**The claim-resolution ledger (near-free, high value):** seal each
`industry_outlook` quarterly vintage (content hash, write-once, the
`macro_prob_claims` pattern); pre-register the metric — realized 3y
industry revenue CAGR from `sharadar_sf1` vs the claim vs the cohort
base-rate control; score at maturity (first 3y resolutions from the
2026-Q3 vintage land 2029-Q3; 12m claims resolve from 2027-Q3). This
converts the existing unvalidated LLM narrative into a measured forward
track without changing the engine.

**Consumption:** the validated trajectory replaces/disciplines the static
sector GDP-outlook map behind the EXISTING
`_lookup_industry_growth_anchor` hook; feeds `scenario_prior`'s open
sector socket; supplies the S1 leg of P1.

**Kill criteria:** if the deterministic model cannot beat the cohort base
rate OOS on either horizon, the engine is DEAD as a predictor and the
base rate itself is declared the official trajectory prior (that is a
useful result, not a failure of the program).

### P1 — The priced-in gap layer (strategy capstone)

**Preconditions (gates, in order):** (1) S1 historical gate cleared;
(2) kernel repairs: the ten per-sector exit-multiple constants re-derived
and committed OR deleted (the unclosed DO item) before any CROSS-sector
level read; fix-C enable decision documented (its identity is right; its
measured delta is null — enablement is an economics argument, not an
evidence claim); (3) the naive `forward_model._reverse_dcf` is never a
data source.

**Stock level:** gap_i = S1_predicted_trajectory_i − implied_trajectory_i
(repaired kernel, `apply_fix=True` arm), stated against the implied
FRONTIER range, not the point. Universe: anchor-time survivorship-free
top-N (the `top_n=500` collection pattern; the frozen 96-name panel is
inadmissible for new claims — 2.7× inflation). Anchors: extendable to
~2000 (the kernel needs only PIT fundamentals + spot — consensus is NOT
required) → ~25 annual cohorts at 1y outcomes, ~8 at 3y. WITHIN-sector
ranks first (partially insulated from the level bias); cross-sector only
after gate (2). **Declared bar:** incremental orth-IC at the QV+momentum
rung vs the null floor RE-MEASURED on the same cells (the recorded floor
is panel-specific and flips sign), anchor-block bootstrap, plus a
BOOK-level read (long/short with costs) — the Track-1 lesson is that IC
lift alone does not make a strategy. Ex-Financials/Real Estate
(not invertible); disclosed.

**Sector level (net-new):** coverage-weighted aggregation of name-level
implied trajectories to industry/sector (guards: invertibility coverage
≥ 60% of pool revenue, else withheld), compared to S1's industry
trajectory → "the market prices industry X for high-branch growth that
S1's distribution puts at p85" style reads. Historical panel: same
reconstruction, ~20y.

**Branch-conditional read (the sharpest form, per the theme layer):**
for each theme, invert the exposed names/industries and locate the implied
trajectory within the branch set — WHICH thesis is priced (the current
cross-section already shows supercycle-branch pricing in names like PANW
at 44.5% and AVGO at 36.4% implied growth). The contrarian selection is
where the priced branch diverges from the evidence-track branch — in
EITHER direction (the engine must be equally able to say "the bear thesis
is priced and the milestones favor the bull").

**Consumption:** sector over/underweights + within-sector name selection
where the predicted trend is unpriced; user-facing surface via the
existing `driver_reprice` pattern; once live, scored FORWARD through
`forecast_resolver`/`forward_ledger` — never re-backtested in place.
Admission of any tradable expression goes through the standard gates.

### M1 — Macro-regime probability claims (v2 family)

**Claim family (NEW model_version — the v1 prereg freezes its own family;
v1 rows never edited, both accrue):** per economy (23 BIS universe where
data supports): P(recession begins within 12/24/36m) (binary Brier vs the
climatology base rate); GDP/CPI quantile claims extended to
target-year+2; optionally P(inflation-regime shift) as a labeled
secondary. Center/bands from the surprise panel per the v1 convention.

**What must be built (from the gap list):** a horizon-indexed claim table
(the `macro_prob_claims` sealing pattern with a `horizon_months` key);
`macro_base_rates` conditions extended to `_24m`/`_36m` (the
`_recession_within_12m` generalization); duration-conditional hazards over
`macro_regime_episodes` estimated against NBER (not the self-referential
classifier labels); a multi-year resolution scheduler (claims that wake at
t+24/36m); multiclass/binary proper scoring added beside the existing
CRPS. Governance: an explicit acceptance path decision (today nothing
writes `accepted` and the sanctioned read path is permanently empty).

**Historical calibration (admissible):** the deterministic claim rules
(curve/credit-gap/DSR-conditioned hazards) replayed on NBER 1950+ and JST
18×150y with cluster bootstrap — reported as CALIBRATION evidence
(reliability curves, coverage), never as alpha. The probability-never-
trigger rule stands (the 2022-24 curve false alarm).

**Forward clock:** ~23 economies × 3 horizons ≈ 70 recession claims/yr +
the quantile claims. First 12m resolutions 2027; a powered 24/36m
calibration read ~2029–2031. Interim trust rests on the historical
calibration, clearly labeled.

**Consumption:** scenario weights for the LA (`scenario_prior` macro
conditioning), `mvf_mo` derisk inputs (already consuming crisis states),
hedge-sizing context (the ewi monitor), country/duration tilt covariates.

### T1 — Branch-structured theme engine

**Theme object:** each theme carries 2–4 BRANCH THESES. Worked example —
AI:

- **H1 (inference supercycle):** hyperscaler + sovereign capex sustains;
  inference demand replaces training as the growth driver; adoption
  broadens beyond tech. Milestones (dated, falsifiable): hyperscaler
  aggregate capex guidance holds/raises through FY27; disclosed
  AI-attributed revenue growth at the top providers; power-purchase and
  datacenter-buildout commitments executed; GPU lead times/pricing firm.
  Cascade deltas: semis (+, hop-1), AI software (+, hop-1), utilities/
  power (+, hop-2), datacenter REITs (+, hop-2), networking (+, hop-2).
- **H2 (capex bubble / unclear end-use — the Damodaran-style view):**
  end-use monetization stalls; capex→revenue conversion deteriorates;
  depreciation schedules stretch; orders roll over. Milestones: capex
  guidance cuts; the ratio of AI-supplier revenue growth to hyperscaler
  AI-revenue growth deteriorating (the vendor-financing signature);
  falling utilization/lead times; write-downs. Cascade deltas: semis (−,
  with order-book lead), utilities demand-plan revisions (−, lagged),
  supplier ROIC compression, hyperscaler margin relief (+, hop-2).

Branch probabilities update on milestone resolution — write-once claims,
Brier-scored, on the existing sealing machinery. The BEAR branch is
deliberately the more deterministic one: hype-phase mechanics
(valuation spread of theme basket vs within-industry controls),
capex/OCF ratios, capex→revenue conversion, diffusion position — all
computable from the PIT panel and HISTORICALLY BACKTESTABLE (these state
variables join the S1-phase historical program).

**Fundamental-trajectory claims:** per theme, basket revenue growth vs
the control-universe growth at 1/2/3y and margin trajectory — the
`theme_forward_ledger` scaffolding cloned with the payload swapped from
basket returns to basket FUNDAMENTALS (sealing, seeding, K=30 controls,
digests unchanged). ~10 themes × ~5 claims × 3 maturities → first
calibration reads 2028–29.

**Process gates:** all LLM-authored branch/claim content passes the
existing measured verification gate (symbol resolution + mechanism
fact-check); zero historical LLM evaluation without re-running
`cutoff_leakage_diagnostic.py` (standing rule). The sealed selection
ledger is neither duplicated nor amended; its 18mo kill (2028-01-27)
arbitrates selection skill independently.

**Consumption:** branch-weighted cascade deltas become S1's theme-shock
overlay; branch probabilities and falsifier states feed the LA briefing
and the theme surface; the hype-phase state is a crowding covariate for
anything touching theme-exposed names; P1 consumes the branch set for its
branch-conditional read.

---

## 6. Shared contracts and clocks

**Consumption contract (all engines):** outputs are priors, covariates,
scenario weights, and briefing context. No output gates accrual, sizes a
position, or becomes a signal without its own admission prereg. The
existing hooks: `_lookup_industry_growth_anchor` (S1),
`scenario_prior` (S1/M1), `mvf_mo` overlay (M1), LA briefing blocks
(all), theme surface (T1), `driver_reprice` (P1).

**Governance prerequisites to decide before building:** (i) an acceptance
path for governed state reads (nothing writes `accepted` today); (ii) the
multi-year claim-resolution scheduler; (iii) the kernel-repair DO item
(sector exit-multiple scales) for P1's cross-sector leg.

**Validation clock:**

| When | What resolves |
|---|---|
| At build time | S1 historical gate; M1 historical calibration (NBER/JST); T1 hype-phase/diffusion/capex-conversion backtests; P1 historical panel (post-S1) |
| 2027 | First `macro_prob_claims` v1 resolutions; first S1 12m claim resolutions (from 2026-Q3 vintages); Track-1 arm ledger kill read (2027-07) |
| 2028-01-27 | Theme selection-edge 18mo KILL read (sealed ledger) |
| 2028–29 | CPI claim calibration floor (≥40/subject); theme fundamental-claim first reads; M1 12m forward calibration |
| 2029-Q3 | First `industry_outlook` 3y claim resolutions |
| 2029–2031 | M1 24/36m calibration; theme 3y/5y ledger reads |

**Build order and per-phase kills:** **S1 → P1 → M1 → T1.**
S1 dies (as a predictor) if it cannot beat the cohort base rate OOS — the
base rate then becomes the official prior. P1 dies if the gap's
incremental orth-IC at the QV+momentum rung fails the re-measured null
floor or the book-level read is null — recorded, not retried. M1's
deterministic rules die per-claim-type on historical calibration failure.
T1's branches die by falsifier; the fundamental-claims ledger inherits the
sealed ledger's kill discipline.

---

## 7. Sources

**In-house (all under `services/api/docs/forecasting/` unless noted):**
`result-macro-pattern-mining-v1.md`, `result-macro-unpriced-leading-v1.md`,
`result-country-cycle-pod-v1.md`, `result-macro-revision-pod-v1.md`,
`result-dalio-template-validation-v1.md`, `result-ewi-hedge-sizing-v1.md`,
`result-macro-rotation-loo-v1.md`, `prereg-macro-prob-claims-v1.md`,
`prereg-cycle-state-covariates-v1.md`,
`theme-forward-ledger-preregistration.md`,
`theme-comprehension-surface-and-emergence-detector.md`,
`economic-constraints-program-v1.md`, `implied-bar-ic-{prereg,results}.md`,
`fixc-outcome-arbitration-{prereg,results}.md`,
`fixc-repair-panel-retest-results.md`,
`xe-lam-and-ttm-investigation-2026-08-01.md`,
`reverse-dcf-inflation-fix-results.md`,
`lead-analyst-remediation-plan-v1.md`, `HANDOVER-2026-08-01.md`, plus the
three 2026-08-06 read-only inventory reports (session record).

**External (web-verified 2026-08-06):**
- Long-horizon growth-forecast skill and overconfidence: CEPR/VoxEU,
  "The accuracy of long-term growth forecasts by economics researchers"
  (https://cepr.org/voxeu/columns/accuracy-long-term-growth-forecasts-economics-researchers);
  Philadelphia Fed SPF horizon materials
  (https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters).
- Thematic/specialized ETF post-launch underperformance: Ben-David,
  Franzoni, Kim, Moussawi, "Competition for Attention in the ETF Space,"
  Review of Financial Studies 36(3)
  (https://academic.oup.com/rfs/article-abstract/36/3/987/6655702; NBER
  WP 28369, https://www.nber.org/system/files/working_papers/w28369/w28369.pdf).
