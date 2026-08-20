# Result — G0: the af confound is confirmed, and it is narrower than the pilot claimed

**Run 2026-08-20 under `prereg-af-sector-confound-confirm-v1.md`, declared and committed
(`1d9dccbf`) before the run. Branch `claude/integration-2026-08-20`. Zero LLM spend.**

## Verdict on the declared endpoints — all three pass

| endpoint | statistic | bar | result |
|---|---:|---:|---|
| **PRIMARY** `frac(D_af > 0)` | **0.986** | ≥0.90 | **PASS**, and ≥0.95 so adequately powered |
| **CONTROL** `frac(D_base > 0)` | 0.651 | <0.90 predicted | **PASS** — base does not collapse |
| **DISCRIMINATING** `frac(D_af − D_base > 0)` | **0.927** | ≥0.90 | **PASS** |

Under PIT SIC sector, n=701 after dropping 33 singleton-sector rows as declared:
af 0.1094 → 0.0584 (collapse 0.0510); base 0.0623 → 0.0563 (collapse 0.0060).

**The confound is real, it survives an independent taxonomy, and the control rules out
mechanical attenuation.**

## But the pilot overstated it, and the correction matters

The pilot reported af collapsing 0.1061 → 0.0055 — a 95% loss. Under an independent SIC
taxonomy the collapse is 0.1094 → 0.0584, about 47%. Same cohort, same harness, different
sector source.

That discrepancy is itself the finding. Running **both taxonomies on an identical row set**
(n=676, the taxonomies agree on 70.9% of assignments):

| signal | raw | SIC-neutral | FMP-neutral |
|---|---:|---:|---:|
| `sig_ev_div` (af) | 0.0924 | 0.0597 | **−0.0055** |
| `sig_base` (holistic) | 0.0550 | 0.0526 | 0.0604 |
| `sig_rand` (control) | −0.0732 | −0.0616 | −0.0630 |

**FMP is the taxonomy the kernel itself keys on** — `_sector_exit_multiple`,
`_sector_not_invertible` and `quality_wacc_compression` all branch on that sector string. SIC
is constructed independently of it.

Demeaning by the kernel's own grouping destroys af. Demeaning by an independent economic
grouping takes about a third. If af's edge were genuine economic sector exposure, both would
hurt it comparably. They do not.

**So the effect is not "af is a sector bet" in the economic sense — it is narrower and worse:
af's edge is aligned with the kernel's internal sector bookkeeping.** That is what the
mechanism predicts. The premium can land only in revenue `g0`, and how much premium there is
to misplace is decided by sector-keyed branches, so the artifact is imprinted with the
kernel's own partition rather than with economic sector.

`sig_base` is unmoved by either treatment. It is the better-supported Layer-2 candidate — the
one part of the pilot's conclusion that survives intact.

## Read spreads, not levels

`sig_rand` reads −0.06 to −0.07 in every arm where pure noise should read 0, so absolute
levels in this frame are unreliable. Against the control in the same arm:

| signal | raw | SIC-neutral | FMP-neutral |
|---|---:|---:|---:|
| af − rand | 0.166 | 0.121 | **0.058** |
| base − rand | 0.128 | 0.114 | 0.123 |

**af's edge over the control is taxonomy-dependent; base's is stable.** That is the robust
form of the claim and the one to cite.

## Consequence for B.4.1 — a sharper gate than the one already sent

The gate handed to the kernel-repair session was "af's sector-neutral orth-IC should move back
toward its raw value," anchored on the pilot's 0.0055. **Superseded.** The better test:

> After the repair, the FMP-sector-neutral and SIC-sector-neutral readings of af should
> **converge**. They currently sit at −0.0055 and 0.0597. If the kernel stops encoding its own
> sector partition into the implied bar, the choice of taxonomy should stop mattering.

This is sharper because it is a *within-run* comparison needing no external benchmark, and it
fails loudly if the repair fixes levels while leaving the partition imprinted.

## What this does not establish

- **Not** that af has no forward alpha. The sealed `assumption_value_gap:v1` ledger matures
  2027 and is untouched. Its prior should now be that ~half its measured IC is economic-sector
  exposure and most of the rest is a kernel artifact.
- **Not** that `sig_base` has alpha. It is stable under these treatments; that is not the same
  claim, and it has never been preregistered.
- **Still one cohort, one regime** (2024-25, 108 mid-caps, 19 correlated anchors). The
  out-of-window cohort remains deferred behind the kernel repair, as declared in the prereg.
- Sector is current-vintage in both taxonomies. `pit_ticker_reference` is PIT in construction
  but was read today, so a reclassified name carries today's label.

## Reproduce

    cd services/api && PYTHONPATH=. python scripts/measure_af_sector_confound.py

Sector maps frozen at `app/evals/results/af_cohort_sectors.json` (FMP) and
`af_cohort_sectors_pit.json` (SIC).
