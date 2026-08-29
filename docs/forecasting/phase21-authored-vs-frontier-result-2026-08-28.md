> **SUPERSEDED ON THE HEADLINE, 2026-08-29.** This run priced on a kernel missing
> all seven DCF v2 flags. Re-run under corrected parity: **78% inside, not 63%**,
> and the "misses concentrate where the frontier is narrow" finding is **refuted**
> (11.1pp for hits vs 10.4pp for misses). The directional split survives. See
> `corrected-parity-rerun-2026-08-29.md`. Kept unedited below as the record of
> what was measured and claimed at the time.

# Phase 2.1 gate — do historically authored growth rates lie on the price-consistent frontier?

**Date:** 2026-08-28
**Script:** `services/api/scripts/phase21_authored_vs_frontier.py`
**Data:** `services/api/app/engines/frontier/artifacts/phase21-authored-vs-frontier-2026-08-28.json`
**Gate defined in:** `analytical-core-architecture-v1-2026-08-28.md` §7 Phase 2.1

## Question

Track B has the LLM author `growth_cagr` per scenario, which the engine prices
deterministically. Track A separately inverts the price into the set of
`(growth, margin)` pairs consistent with it. **Nothing forces the authored rate to be
a member of that set.** If most authored rates lie off the manifold, the scenario is
not a statement about what the price requires — it is a separate DCF that happens to
run on the same ticker, and the migration in the architecture doc becomes a
replacement.

## Method

Every persisted `lead_analyst:v1` row carrying an authored base `growth_cagr`
(`checklist.per_scenario_assumptions.base.growth_cagr`). For each, rebuild the
point-in-time kernel at that run's date (`build_pit_kernel`, anchor-bounded
fundamentals / spot / WACC — no lookahead), take the frontier, and test membership
in `cagr_range`.

The comparison is definitionally sound: `growth_cagr` becomes
`revenue_growth_overrides=[g]*5` (`analyst_tools.py:4949`) — a flat 5-year revenue
growth rate, the same unit as `implied_5y_cagr`.

**Scored against the price each run actually valued against** (`price_snapshot`),
not the PIT close, where the two differ by >0.5% (26 of 46 rows). Otherwise the
known stale-screener-price defect would be scored as an authoring failure. Two MSFT
rows on 2026-08-27 ran against $418.57 and three against $496.37 on the same day;
each is scored against its own.

## Result

| | |
|---|---|
| LA rows | 94 |
| no authored base growth (timeout / fallback runs) | 20 |
| no frontier at anchor (non-invertible, or <3 grid points) | 28 |
| **scored** | **46 rows, 25 distinct symbols** |
| **base authored rate INSIDE `cagr_range`** | **29/46 (63%)** — per-symbol 15/25 (60%) |
| bear inside | 13/46 (28%) |
| bull inside | 25/46 (54%) |
| median frontier span | 10.9pp |

### The misses are structured, not noise

**They concentrate where the price is most informative.** Median frontier span is
**11.2pp for the hits and 5.0pp for the misses**. The tighter the price pins the
possibility set, the more likely a freely authored number falls off it — which is
exactly the regime where the constraint carries information.

**Direction splits by cohort.** 10 authored below the range, 7 above. The "above"
group is almost entirely names whose frontier is **entirely negative** — the price
implies revenue *decline* and the analyst authored growth:

| Symbol | Authored | Price-consistent range | Miss |
|---|---|---|---|
| ADBE | +10.0% | −8.2% .. −6.2% | 16.2pp (8.3× span) |
| EOG | +2.0 .. +4.0% | −8.2% .. −5.8% | 7.8–9.8pp (3.3–4.1× span) |
| CTSH | +4.5% | −8.9% .. −4.0% | 8.4pp (1.7× span) |

The "below" group is the mirror — the analyst materially less optimistic than any
path the price allows:

| Symbol | Authored | Price-consistent range | Miss |
|---|---|---|---|
| AMD | 20.0% | 33.9% .. 46.9% | 13.9pp (1.08× span) |
| AVGO | 18.0% | 28.5% .. 36.6% | 10.5pp (1.29× span) |
| VEEV | 12.5% | 18.9% .. 35.7% | 6.4pp (0.38× span) |

**7 of 17 misses are more than one full span outside.** The remaining 10 are
near-boundary (≤0.6× span), several under 1pp — MSFT 0.8pp, KO 0.8pp, KMB 0.2pp,
NOW 1.1pp.

## Verdict

**The gate does not flip the migration into a replacement.** A majority of authored
base cases are price-consistent, so Track B is not systematically detached from the
price it values against.

But 37% are not, and the failures are not errors so much as **unsurfaced
disagreements with the price**. AMD authored at 20% against a price requiring 33.9%
is the analyst saying *this price cannot be met* — the single most decision-relevant
statement in the analysis. Today it is buried inside a scenario bundle and quietly
converted into a DCF number, where it reads as a valuation rather than as a
disagreement.

This **strengthens** the §2 design rather than weakening it. Under the re-solve, an
authored point that cannot sit on the frontier is not silently priced: it is either
refused by the arclength cap or surfaced explicitly as *"we do not believe this price
is reachable, by this much"*.

Bear at 28% inside is the same finding in sharper form. A bear case today is not the
low end of what the price could require — it is a different, lower price. §2.4's
reframing (bear/base/bull as three *positions on one frontier at one price*) is the
correction, and this measures how far the current construction is from it.

## Caveats

1. **`cagr_range` is a 1-D slice, not the solution set.** `implied_frontier` freezes
   `lam` and `T` at the point solution and varies only `(g0, mstar)`. The true
   manifold is 3-dimensional and wider, so **63% is a lower bound on true membership
   and 37% an upper bound on the miss rate.** Near-boundary misses (≤0.6× span) may
   well be reachable at a different fade or ramp; the seven misses beyond one full
   span are unlikely to be rescued by `lam`/`T` alone.
2. **n = 46 rows / 25 symbols.** Small, and measured only on the invertible subset —
   28 of 94 rows had no frontier at their anchor.
3. **Two spot regimes.** 26 rows scored against the run's own price, 20 against the
   PIT close where the two agreed within 0.5%.
4. `apply_fix=True` throughout (the user-facing read-path kernel), under
   `config/prod-parity.env`.
