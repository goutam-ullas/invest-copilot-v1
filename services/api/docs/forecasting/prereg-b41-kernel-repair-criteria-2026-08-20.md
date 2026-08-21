# Pre-registration — B.4.1 reverse-DCF kernel repair, acceptance criteria

**Committed 2026-08-20, before the repair is written.**
Supersedes the criteria sketched in `result-af-sector-confound-independent-check-2026-08-20.md`
§"Adopted for B.4.1". Settled jointly with the integration session across
`result-af-sector-confound-2026-08-20.md`, `-confirm-v1.md` and
`note-gate-a-not-evaluable-2026-08-20.md`.

## What is being repaired

`expectations_inversion` can place a valuation premium only in revenue `g0` — share count is
fixed, terminal margin is regularised to current, there is no multiple re-rating and no
discount-rate channel. Tier-1 effects therefore land in Tier-2 growth, and because sectors
differ in duration the misattribution is **sector-shaped**. It is not only a level error; it
manufactures a cross-sectional pattern that a downstream signal can inherit as false alpha.

## Gate (a) — DEFERRED, not weakened

Not evaluable on any existing cohort. `assumption_signals(ja, kernel)` is a joint product of
the LLM packet and the kernel, and `ja` was never persisted — so every stored `sig_*` is welded
to the kernel that produced it. Regenerating the packets is inadmissible: re-running an LLM
over 2024-25 anchors reintroduces measured cutoff lookahead.

Drivers are now persisted (`6c40cdfc`), so gate (a) applies to the **next** cohort, not this
repair.

**When it does apply, it carries a floor**, because both proposed formulations — af-vs-holistic
differential, and FMP/SIC convergence — pass if the repair simply destroys af:

> af's raw above-null must still exclude zero. Currently **0.1655, 90% CI [+0.080, +0.244]**
> (n=676, anchor-block, seed 17).

**Taxonomy is a pre-registration item.** FMP and PIT/SIC are both ~10 groups at matched df
(20% vs 18% after singleton-drop) and give different verdicts. Genuine economic sector exposure
would be hurt similarly by two independent partitions at comparable df; that it is not is
itself the finding. The taxonomy must be named before the run, not chosen after.

## Criterion (b) — the only gate evaluable today, stated as a variance decomposition

Computed from the kernel alone, no LLM packet required:

```
var(implied CAGR)  =  between-sector  +  within-sector
```

| | requirement | why |
|---|---|---|
| **between-sector** | must **FALL** | this is the sector-shaped misattribution |
| **within-sector** | must be **PRESERVED** | this is the floor |

Stating (b) as a variance component rather than a min–max spread removes a real ambiguity: a
successful repair *should* reduce total dispersion, so "total sd must not collapse" would have
fought the gate it was meant to protect. Flattening the bar toward a constant kills **both**
components and therefore fails. Gate and floor are one measurement on one decomposition.

### Baseline, measured 2026-08-20 (94 symbols, 9 sectors, fixes #1+#2, `apply_fix=True`)

| component | variance (×10⁻⁴) | sd |
|---|---:|---:|
| total | 128.02 | 11.31pp |
| **between-sector** | **17.48** | **4.18pp** |
| **within-sector** | **110.54** | **10.51pp** |
| between share | **13.7%** | |

*Worth noting for whoever writes the repair: between-sector is only ~14% of implied-CAGR
variance. The misattribution is real but it is not the dominant term, so a channel that halves
it moves total dispersion by little. Do not expect a large headline change.*

### The #2b/#3 result, re-expressed under this metric

The decomposition sharpens the earlier verdict rather than softening it:

| config | between (×10⁻⁴) | share |
|---|---:|---:|
| A base | 17.48 | 13.7% |
| B +#2b | 18.08 | 14.1% |
| C +#3 | 17.91 | 14.0% |
| D both | **18.51** | **14.4%** |

Between-sector variance **rises** under every configuration — the component criterion (b)
requires to fall. Lead closed on the better instrument.

## Consensus check — rank only, and only for the bar

The implied bar inverts price, so it *should* order names roughly as consensus does. Rank
correlation with sell-side consensus growth is therefore a legitimate validity check **on the
bar**.

**Level statistics must not be used as a floor.** Median implied − consensus of **+3.8pp**, and
**41/86 inside 5pp**, are the inflation the repair exists to remove. Gating on them would gate
against the repair succeeding. Both are expected to *improve* — median toward 0, count inside
5pp upward — and that is evidence the repair worked, never a floor to defend.

### The boundary

> **The bar may be validated against consensus. Any signal derived from the bar must not be.**

Different objects. The Lead Analyst already agrees with the street on direction ~90% of the
time and sits inside 10% of its number; applying a consensus-agreement check one layer
downstream would institutionalise exactly the anchoring `consensus_independence` exists to
detect.

## What the repair must be

Not a flag flip. `quality_exit_premium` (#2b) is gated to `{Consumer Staples, Consumer
Defensive, Utilities}`; `quality_wacc_compression` (#3) has a beta leg that is zero for any
β ≥ 1 and requires trailing growth < 10% with ROIC > 10%. Neither can reach Industrials,
Healthcare or Technology, which is where the dispersion sits. **A new channel is required, for
the growth/cyclical population those two deliberately exclude.**

## Hazards carried into implementation

1. **Two-key gate.** `apply_fix` AND the `XE_INVERSION_*` flag. Any new channel goes through
   the same mechanism, with `test_apply_fix_default_off_protects_seat` extended to cover it.
   The sealed R1 seat (`assumption_value_gap:v1`, matures 2027) reads the same
   `build_pit_kernel`; a global flag would move its cross-sectional rank and invalidate its
   orth-IC.
2. **Fingerprint.** `kernel_fingerprint()` must enumerate the new channel or pre- and post-repair
   cells become silently incomparable — the same class of hole as the `QV2_MODEL_VERSION`
   staleness found 2026-08-19.
3. **Sabotage-test both keys before any measurement run.** A first attempt at the #2b/#3
   re-grade passed `apply_fix` at its default False, making every config byte-identical; it
   would have been reported as "the fixes are inert" with the switch never connected.

---

# AMENDMENT — the measurement universe, pinned 2026-08-21

**Declared before the repair is written.** Added by the session that took over B.4.1.

## Why an amendment was needed

The baseline above records "94 symbols, 9 sectors, fixes #1+#2" but never says **which 94**,
and the harness that produced it was not committed. Criterion (b) is a *comparison against*
that baseline, so an unnamed universe makes the gate unfalsifiable: any later configuration
could be measured on a different set and the difference attributed to the channel.

## The pin

| | |
|---|---|
| universe | `ru:v2` → `research_universe.xe_coverable()` |
| declared size | **103** names |
| membership sha | `20375c1a71c06a1f7db3ed3660b8232f289f5a89e462a7ef5a53796550db8118` |
| harness | `scripts/measure_kernel_sector_dispersion.py` (verifies the sha, raises on drift) |

**Why this universe, stated before the result was seen:**

- **Frozen in code with a membership hash.** `research_universe` says explicitly that git
  history is its pre-registration, because a table row can be edited quietly.
- **Representative by construction** — stratified on sector, size and style. That is precisely
  what a between/within-*sector* decomposition needs. The predecessor `ru:v1` was
  holdings-weighted, which would have weighted the sector means by one seeded portfolio.
- **Derived 2026-07-30 for an unrelated purpose**, three weeks before this repair, so it cannot
  have been selected to flatter a result.
- **CORE only, never the tail.** `research_universe` deliberately leaves the tail unfrozen
  because "nothing is scored cross-sectionally on the tail" — and this is a cross-sectional
  score.
- **`xe_coverable()` rather than `CORE_V2`**, so names the FCF inversion structurally cannot
  price are out of the denominator from the start and no configuration can move `n` by changing
  invertibility on names that were never invertible.

## The frozen baseline on that universe

Both keys sabotage-tested first: `apply_fix` moves 88 names, the env flags move 88 names,
**BOTH KEYS CONNECTED**.

| config | n | total | between | within | between share |
|---|---:|---:|---:|---:|---:|
| all channels off | 85/103 | 137.95 | 40.91 | 97.04 | 29.7% |
| **A base (#1+#2) — FROZEN BASELINE** | **88/103** | **117.90** | **16.92** | **100.99** | **14.3%** |

*(variances ×10⁻⁴)*

Sector means, implied 5y CAGR: Technology 18.5, Basic Materials 12.5, Healthcare 11.8,
Industrials 10.4, Consumer Defensive 10.2, Consumer Cyclical 9.6, Energy 9.5, Communication
Services 7.5, Utilities 3.8.

**This reproduces the recorded baseline.** 16.92 vs 17.48 and a 14.3% vs 13.7% share, on a
universe of similar construction — so the original measurement stands and the earlier
non-reproduction was an artifact of the arbitrary universe used to test it, not of that
measurement.

## Consequence — a correction to `result-b41-baseline-reproduction-2026-08-21.md`

That document reported the residual at **10.0%** and described the prereg's 13.7% as
oversized. Measured on the pinned representative universe the residual is **14.3%**, and the
prereg's original framing was right. The 10.0% came from the first 200 `analyst_rankings`
symbols — an arbitrary, non-stratified set. **Sector-composition differences move a
between-sector statistic directly**, which is exactly why the universe had to be pinned, and
the error is itself the argument for this amendment.

What survives from that document: the live fixes do most of the work. On the pinned universe
they cut between-sector variance **40.91 → 16.92 (−59%)** and its share 29.7% → 14.3%, with
within-sector preserved (97.04 → 100.99, so the bar is not being flattened). The class of fix
works; #2b, #3 and fix C failed on reach, not on approach.

## What the repair is now measured against

Any new channel is run on **exactly this universe**, at `apply_fix=True`, with both keys
sabotage-tested in the same process, and compared against **between 16.92 / within 100.99**.
Between must fall; within must be preserved; `n` must not fall materially.
