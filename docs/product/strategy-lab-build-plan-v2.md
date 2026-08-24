# Strategy Lab — Build Plan v2

**Date:** 2026-08-24
**Branch:** `claude/transition-product`
**Supersedes** the Phase B section of `transition-product-build-plan-v1.md`.

The Transition tab is the strategy lab. This plan covers four things: fixing a
century layer I under-built, wiring the copilot into the lab, letting the user
choose the measurement window, and adding forward scenarios.

---

## 1. The century layer has five legs, not three

I wrote that the century view carries equity, bond and bill because "no gold,
commodity or trend series reaches back that far". Checked against what is
actually on disk, that was wrong for two of the four and overstated for a
third.

| Sleeve | Why it is missing today | Whose limit |
|---|---|---|
| **Broad commodities** | AQR *Commodities for the Long Run* — 1,780 monthly rows, **Feb 1877 → May 2025** — is in `d4-extended-sources-v1/aqr_commodities/`, downloaded and never ingested | **Mine** |
| **Regional equity** | JST is already in `asset_return_annual`: 18 countries of equity returns 1870–2020. The lab collapses all of them into one equity leg *by choice* | **Mine** |
| **Gold** | World Bank CMO starts 1960M01, and gold was pegged under Bretton Woods until 1971 with US private ownership illegal 1933–74. Pre-1971 there is no investable gold *return* | **Real to 1971**, available after |
| **Managed futures** | Trend-following is reconstructible from futures prices back to ~1880, but that is a model of a strategy, not an observed fund | **A judgement**, not a data gap |
| **Inflation-linked bonds** | UK linkers 1981, US TIPS 1997 | **Genuinely absent** |

**B0-a. Ingest the long-run commodity series.** AQR monthly excess returns from
1877. Excess of what matters: these are *excess* returns over cash, so they
have to be added to a bill return to become a total return, and getting that
wrong would overstate the sleeve by the whole cash rate.

**B0-b. Ingest gold from 1971.** Not 1960. The pegged decade would show a
near-zero-volatility asset that was in fact illegal to hold.

**B0-c. Split the century equity leg by region.** JST already carries per
country. US, developed ex-US and a global blend are derivable now.

**Each leg declares its own start**, and a mix's century window becomes the
intersection — the same discipline the instrument lab already enforces. Only
inflation-linked bonds remain a true absence, and it stays named.

---

## 2. Nine copilot tools

The registry is `_register(name, description, parameters, handler)` in
`copilot_tools.py` (69 tools already) and `PanelCommandProvider` is the bus
that lets chat drive the panel. The mechanism exists; the lab has nothing on
it.

| Tool | Why it is needed |
|---|---|
| `lab_get_state` | Without it the copilot answers about a mix it cannot see |
| `lab_set_mix` | Absolute weights |
| `lab_adjust_mix` | Relative changes — "more gold, less US" |
| `lab_backtest` | Engine exists, unregistered |
| `lab_century_view` | Engine exists, unregistered |
| `lab_stress_episode` | "What did this do in 2022" |
| `lab_save_mix` / `lab_compare_mixes` | The shelf, from chat |
| `lab_explain_window` | Why the window is short, what is truncating it, what it becomes without that holding |
| `lab_asset_catalog` | What can be held, over what span, with what caveat |

**The rule that matters: an adjustment must name its funding source.** "More
gold" is underspecified — from what? Either the tool requires it or it states
what it did ("took 5% from global equity, the largest holding"). Silently
rebalancing to keep the sum at 100 changes a decision the user thought they
were making.

The perimeter is unchanged: the copilot executes instructions and reports
consequences. "What should I hold" comes back as options with their records
attached, never a pick.

---

## 3. A custom measurement window

Both horizons get a range control — months for instruments, years for the
century — bounded by the mix's own coverage.

**The guard is the feature.** Choosing your own window is exactly how a
backtest is made to lie, so the panel states what the chosen window *excludes*:
"this range leaves out the 2020 crash and the 2022 inflation shock". Presets
that are honest by construction — *since 2020*, *the hiking cycle*, *the
1970s*, *1929–1939* — sit alongside the free range so the interesting windows
are one click rather than a hunt.

The confidence tiers already built apply unchanged: under a year, no
annualised figures.

---

## 4. Forward scenarios — as sensitivity, never forecast

Feasible, worth building, and the hard part is already settled in this
repository. `f8-unconditional-forward-simulation-v1` establishes the house
method:

```
block_length_months: 12          shared_cross_sleeve_blocks: true
months_per_path: 120             structural_cases_have_probabilities: false
paths_per_case: 10000            historical_return_level_removed: true
probabilistic_regime_conditioning: REJECTED_FOR_ALL_FRONTIER_POINTS
```

Two of those lines carry the whole argument. **The historical return level is
removed**, so the simulation produces *dispersion* rather than a return
forecast — how wide the range is and how bad the bad paths get, not where the
middle lands. And **shared cross-sleeve blocks** preserve the joint behaviour
of assets, so a scenario cannot accidentally diversify away a correlation that
actually holds in a crisis.

That gives a clean division of labour, and it is also the perimeter:

> **The user supplies the return level. The engine supplies the shape around
> it.** We never forecast; we compute the consequence of *your* forecast.

### What gets built

**F1. Scenario arithmetic.** You set the inputs — equities −30% over a year,
bonds +5%, gold +20%, inflation 6% — and the mix's consequence is computed.
Pure arithmetic on user-supplied numbers, exact, and not a forecast in any
sense.

**F2. Historical analogue.** "Every 12-month stretch where inflation ran above
5%" — find them in the century record and show what this mix did across each.
Measurement, filtered by a condition, with the small-n stated because there are
usually fewer such stretches than people expect.

**F3. Dispersion bootstrap.** Codex's method, applied to a user-defined mix and
a user-supplied return level. Twelve-month blocks, shared across sleeves,
10,000 paths, level removed. Output is a fan of *outcomes around your
assumption*, plus the share of paths that end below where they started.

### What is refused

**Fitted-parameter Monte Carlo presented as probability.** Drawing from a
normal with the historical mean and volatility produces a chart that looks like
knowledge and is not: it assumes the future's distribution equals the past's,
misses the tails, and its "90% band" describes the model rather than the world.

**Any "chance of reaching your goal" number.** It is the most common output in
retail finance and the least defensible, and it is much closer to advice than a
sensitivity is.

**Probabilities attached to structural cases.** The research rejected this
explicitly and the product should not quietly reintroduce it.

Multi-period paths with invented dynamics are out of scope: single-period or
user-specified-path scenarios are arithmetic, and anything longer goes through
the bootstrap rather than a model.

---

## 5. Sequence

```
1. B0-a/b/c  century legs — commodities 1877, gold 1971, regional equity
2. Custom window on both horizons, with the exclusion guard
3. Nine copilot tools + the funding-source rule
4. F1 scenario arithmetic
5. F2 historical analogue
6. F3 dispersion bootstrap
```

F1 first among the forward work: it is the most useful, the most defensible,
and it needs no simulation machinery at all.

---

## 6. Unchanged constraints

Nothing here ranks a mix, proposes one, or attaches a probability to a future.
The lab computes consequences of choices the user makes. The policy statement
is authored by them. The professional review of the transition path (C4)
remains the gate on external users.
