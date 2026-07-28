# Equity-Leg Factor Expansion — v1 (2026-07-28)

*Lever 2 of the breadth-gap plan (`breadth-gap-closure-plan-v1.md` §9): raise the deterministic equity leg's own Sharpe `s`, not book count. The multistrat ensemble Sharpe ≈ √(Σ sᵢ²) is **dominated by the equity leg**, so lifting that leg's `s` raises the whole ceiling — and this is where "redundant-as-a-pod" equity factors can still pay, as **ensemble seats**.*

Harness: `app/evals/equity_factor_expansion.py` (additive, standalone — does **not** touch `qv_pod.py` or `factor_library.py`). Reuses `factor_library.build`/`_score_factors` + the `factor_confirm` L/S harness. Panel: survivorship-free Sharadar SFA, **50 semi-annual anchors 2000–2024, avg 5,751 names/anchor**, PIT (SF1 `datekey ≤ anchor`; prior-year fields `datekey ≤ anchor−300d`; STR shifted strictly before the forward window), within-(anchor,sector) z, winsorized L/S (sector p2/p98), net-of-cost at 10/20 bps. Builds on `factor-engine-quality-value-core`, `deep-backbone-survivorship-free-validation`, `equity-pod-orthogonality-verdict`.

---

## 0. TL;DR — the verdict

**Current leg:** `qv_factor:v1` = QUALITY 0.50 + VALUE 0.50 (net L/S Sharpe **1.26** @180d on this panel; unbeaten static core).

**One factor earns a seat: NET SHARE ISSUANCE / BUYBACK (`nsi`).** It is the only pre-registered factor (beyond the QV core + the already-known gated-momentum satellite) that clears **both** gates:
- **Real premium** — SN-IC@365 **+0.095** (CI [+0.083, +0.108], 2nd-highest after lowvol), net L/S Sharpe **0.95** (cost-robust: 0.97/0.95/0.94 at 0/10/20 bps), decile monotonicity **0.86**, large-cap Sharpe **0.57**, positive in **all 7 regimes**, IC *rises* with horizon (0.064→0.075→0.095 @90/180/365d = a genuine slow premium, not a lookahead spike).
- **Incremental over the seats** — residualized incremental SN-IC over QV **+0.063** (frac>0 **1.0**, p5 +0.051) and over QVM **+0.045** (frac>0 **1.0**, p5 +0.032).
- **Lifts the leg** — `qv_nsi15` (QV + 15% nsi) net Sharpe **1.31 vs 1.26**, and improves **both** OOS halves (H1 1.19→1.20, H2 1.34→1.44), for a small maxDD cost (−3.9%→−6.2%).

**Everything else is rejected as a seat** — either null, reversed, redundant, or (critically) an **IC mirage that is untradable as a dollar-neutral L/S**:
- **LOWVOL / BAB** — *highest* incremental IC (+0.127 over QVM, frac 1.0) **but adding it to QV halves the net Sharpe (1.26 → 0.70–0.80) and blows maxDD to −20%.** The short leg (high-vol names) crashes-then-bounces survivorship-free → the rank-IC is real but the L/S book is low-Sharpe/high-drawdown. **REJECT as an equity-leg seat** (its home is a long-only defensive tilt, not the market-neutral leg). *This is the headline methodological finding: the incremental-IC gate is necessary but NOT sufficient — you must also confirm the seat lifts the tradable QV Sharpe.*
- **MOMENTUM** — real premium (IC +0.069) but a **static** QVM craters to net 0.70 (maxDD −36%). Confirms the prior verdict: momentum's home is the **trending-gated satellite** (`factor-engine-quality-value-core`), not a static seat.
- **GROWTH** — SN-IC ≈ **0** (−0.002, CI straddles 0); incremental over QV +0.002 (frac 0.64). It is just short-value; **REJECT** (distinct-premium hypothesis falsified).
- **SHORT-TERM REVERSAL** — IC +0.018@90d decays to −0.016@365d, turnover 0.64 (highest), net Sharpe ≈ 0 after cost. Real but too-short-horizon + too-turnover-heavy for a ~90d-hold leg. **REJECT.**
- **INVESTMENT / CMA** — marginal (IC +0.021), incremental over QVM +0.004 (frac 0.73, fails the bar). **REJECT** (subsumed by quality).
- **ACCRUALS** — **reversed** on this panel (IC −0.017), incremental over QV −0.013. **REJECT** (as prior work found).
- **SIZE / SMB** — **reversed** survivorship-free (IC −0.107; large beats small), incremental −0.098. **REJECT as a long-small factor** (it is a large-cap-quality conditioner, not a return seat).

**Proposed enhanced leg:** `qv_factor:v2` = **QUALITY 0.425 + VALUE 0.425 + NSI 0.15** (keep the gated-momentum satellite as the separate conditional sleeve, unchanged). Expected `s` uplift: **~+4% on the equity leg** (net 1.26 → 1.31 on this panel; cost-robust + OOS-consistent), which flows ~1:1 to the ensemble ceiling because the equity leg dominates √(Σsᵢ²). Modest but **free, durable, and orthogonal**. This is a proposal — the parent session decides + wires it.

---

## 1. Method (what each gate measures)

Two questions per factor, both pre-registered (the factor set is the FF5 + momentum + quality/BAB canon + accruals/reversal/issuance — **not** a data-dredge; every factor's honest verdict incl. rejects is reported):

**(1) Is it a REAL premium here?** — on the survivorship-free panel: net-of-cost winsorized L/S Sharpe @180d (0/10/20 bps + turnover), decile monotonicity (a real factor ranks returns across all 10 deciles, not just the tails), per-regime SN-IC across all 7 regimes, overall SN-IC + anchor-block 95% CI, and large-cap-only (top-40% by mktcap) Sharpe (the investability acid test).

**(2) Does it add INCREMENTALLY beyond the QV(M) seats?** — the SEAT gate. Per (anchor,sector) residualize the factor's within-sector rank-z on the existing seats' z ({quality,value} = QV; {quality,value,momentum} = QVM) via OLS, then Spearman(residual, realized) per anchor = the incremental IC; the metric is the mean per-anchor IC with an **anchor-block bootstrap** (resample anchors → tests generalisation across time). **Seat bar (pre-registered, same as `equity-pod-orthogonality-verdict`): frac>0 ≥ 0.9 AND p5 > 0.** A factor that only re-expresses value/quality residualizes to ~0 and is redundant.

**(3) Does the seat LIFT THE LEG?** — the tradability check the IC gate can't see: blend the surviving factor into QV at a small weight and compare net L/S Sharpe + both OOS halves + maxDD vs plain QV (1.26). *This is the gate that correctly separates `nsi` (real seat) from `lowvol` (IC that doesn't survive dollar-neutral L/S construction).*

The three NEW factors (missing from `factor_library`) are: `growth` = z-avg(sales YoY, gross-profit YoY); `str` = −(most-recent ~1-month return); `nsi` = −(YoY `sharesbas` growth) = buyback>0 / issuance<0. The other seven (value, quality/RMW, momentum, investment/CMA, accruals, lowvol/BAB, size/SMB) already exist in `factor_library` and are re-measured here on the same 50-anchor panel.

---

## 2. Real-premium results (all 10 factors)

Winsorized L/S @180d, net at 10 bps, 50 semi-annual anchors:

| factor | SN-IC@365 (CI) | net Sh 0/10/20bp | turnover L/S | maxDD | large-cap Sh | decile mono | verdict |
|---|---|---|---|---|---|---|---|
| **quality** (RMW) | +0.086 [.075,.098] | 1.07/1.06/1.05 | 0.19/0.23 | −10% | **0.70** | 0.76 | core (have) |
| **value** | +0.046 [.035,.058] | 0.95/0.94/0.92 | 0.29/0.34 | −15% | 0.46 | **0.94** | core (have) |
| **nsi** (issuance) | **+0.095** [.083,.108] | **0.97/0.95/0.94** | 0.32/0.35 | −17% | **0.57** | **0.86** | **ADD as seat** |
| lowvol (BAB) | **+0.162** [.136,.190] | 0.40/0.40/0.39 | 0.22/0.23 | **−48%** | 0.27 | 0.72 | reject (untradable L/S) |
| momentum | +0.069 [.051,.088] | 0.41/0.39/0.38 | 0.47/0.44 | **−51%** | 0.06 | 0.65 | gated satellite only |
| investment (CMA) | +0.021 [.014,.030] | 0.38/0.36/0.33 | 0.41/0.42 | −26% | 0.38 | 0.39 | reject (marginal) |
| accruals | −0.017 [−.026,−.009] | 0.23/0.21/0.19 | 0.33/0.36 | −27% | 0.52 | 0.22 | reject (reversed) |
| growth | −0.002 [−.011,+.006] | 0.02/0.00/−0.03 | 0.38/0.39 | −27% | −0.17 | 0.01 | reject (≈0 / short-value) |
| str (1-mo reversal) | −0.016 [−.030,−.005] | 0.03/0.00/−0.04 | **0.64/0.66** | −30% | 0.13 | 0.06 | reject (horizon+turnover) |
| size (SMB) | −0.107 [−.135,−.085] | −0.29/−0.30/−0.30 | 0.11/0.08 | −85% | −0.07 | −0.88 | reject (reversed) |

**Per-regime SN-IC@365 (all 7 regimes):** the two factors that are positive in **every** regime are **quality** and **nsi** (nsi: dotcom +0.14, recovery +0.07, GFC +0.08, ZIRP +0.08, late +0.08, COVID +0.09, inflation +0.16) and **lowvol** (all positive, strongest in inflation/dotcom +0.22). value is positive 7/7 here too. momentum flips negative in COVID (−0.056, the Daniel-Moskowitz crash). size and accruals are reversed nearly throughout. Full matrix in `/tmp/efe.sum` / the harness output.

---

## 3. Seat test — residualized incremental IC (anchor-block bootstrap)

Incremental SN-IC over the existing seats; **bold = clears the frac≥0.9 ∧ p5>0 bar:**

| factor | incr-IC over **QV** [p5,p95] frac>0 | incr-IC over **QVM** [p5,p95] frac>0 | seat-IC verdict |
|---|---|---|---|
| **nsi** | **+0.063 [.051,.076] 1.00** | **+0.045 [.032,.059] 1.00** | **clears both** |
| lowvol | +0.137 [.109,.163] 1.00 | +0.127 [.101,.151] 1.00 | clears IC, **fails §4** |
| investment | −0.008 [−.019,+.004] 0.13 | +0.004 [−.006,+.014] 0.73 | fails |
| growth | +0.002 [−.009,+.013] 0.64 | +0.001 [−.008,+.010] 0.59 | fails (redundant w/ value) |
| str | −0.003 [−.017,+.010] 0.36 | +0.005 [−.007,+.016] 0.75 | fails |
| accruals | −0.013 [−.023,−.003] 0.02 | −0.003 [−.012,+.007] 0.31 | fails (reversed) |
| size | −0.098 [−.120,−.075] 0.00 | −0.091 [−.112,−.069] 0.00 | fails (reversed) |

Only **nsi** and **lowvol** add rank-predictive power beyond QV(M). Everything else residualizes to ≈0 or negative — i.e. it is already captured by quality+value(+momentum), the redundancy the pod work kept finding on the equity axis.

---

## 4. The tradability gate — why lowvol is rejected despite the highest incremental IC

Blend each survivor into QV at a small seat weight; net L/S Sharpe @180d, OOS halves (H1 2000–2012 / H2 2012–2024), maxDD:

| blend | gross Sh | **net Sh** | H1 / H2 (OOS) | maxDD | calmar | turnover |
|---|---|---|---|---|---|---|
| **qv (control)** | 1.28 | **1.26** | 1.19 / 1.34 | −3.9% | 2.04 | 0.24/0.28 |
| **qv_nsi10** | 1.30 | **1.29** | 1.19 / 1.40 | −5.5% | 1.59 | 0.26/0.29 |
| **qv_nsi15** | 1.33 | **1.31** | 1.20 / 1.44 | −6.2% | 1.45 | 0.26/0.30 |
| qv_lowvol10 | 0.81 | **0.80** | 0.58 / 1.11 | −19.7% | 0.41 | 0.26/0.28 |
| qv_lowvol15 | 0.71 | **0.70** | 0.48 / 1.01 | −25.1% | 0.31 | 0.26/0.27 |
| qv_nsi_lv (10/10) | 0.81 | 0.80 | 0.58 / 1.11 | −20.8% | 0.41 | 0.26/0.28 |
| qvm (static mom) | 0.70 | 0.70 | 0.50 / 1.11 | −35.8% | 0.20 | — |

**`nsi` lifts the leg on every axis that matters** — net Sharpe up (1.26→1.31), both OOS halves up, cost-robust (net≈gross), only a small maxDD cost. **`lowvol` destroys it** — its high rank-IC comes from a dollar-neutral L/S whose short leg (high-vol survivors) has explosive drawdowns, so blending it in halves the QV Sharpe and quadruples the maxDD. The incremental-IC gate alone would have wrongly admitted lowvol; the net-Sharpe-lift gate is what catches it. (Same mechanism the `factor-engine-quality-value-core` winsorization lesson flagged, now shown at the blend level: `qvlv` was 0.59 there, ~0.70–0.80 here.)

---

## 5. Proposed enhanced equity leg + expected `s` uplift

**`qv_factor:v2` = QUALITY 0.425 + VALUE 0.425 + NSI 0.15** (within-sector z, dollar/sector-neutral L/S, monthly rebalance, ~90d hold — same construction as v1).

- **Keep unchanged:** the **trending-gated momentum satellite** (WM≈0.3, gate = VIX < trailing-mean) as the *separate conditional* sleeve — it beats static QV on both Sharpe and maxDD only when gated; a static momentum seat dilutes (qvm 0.70). Do **not** fold momentum in statically.
- **Do NOT add:** lowvol (untradable L/S), growth/str/investment/accruals/size (null/reversed/redundant).

**Expected uplift:** equity-leg net Sharpe **1.26 → ~1.31** on this panel (+~4%), OOS-consistent across both halves, cost-robust. Because the ensemble Sharpe ≈ √(Σ sᵢ²) is dominated by the equity leg, a +4% leg improvement flows ~proportionally to the ensemble ceiling. Small, but **free, durable, orthogonal, and it stacks with the gated-momentum satellite.**

**Magnitude caveat (do not over-read the 1.3):** these are full-universe (~5,700-name) winsorized L/S Sharpes; the *deployable* large-cap version is much lower (~0.4–0.5 per `qv-decomp`). The load-bearing claim is the **relative** lift (qv→qv_nsi) + nsi's healthy **large-cap** standalone Sharpe (0.57) and large-cap incremental, which should carry to the deployable book. The seat is a smart-beta refinement, not new alpha (nsi is a known FF-adjacent premium — issuance/buyback).

---

## 6. Per-factor verdict summary

| factor | real premium? | incremental over QV(M)? | lifts QV leg? | **verdict** |
|---|---|---|---|---|
| **nsi** (issuance/buyback) | yes (IC +0.095, all-regime, cost-robust) | **yes** (frac 1.0) | **yes** (1.26→1.31) | **ADD — seat @0.15** |
| lowvol (BAB) | yes (IC +0.162) but low-Sharpe/high-DD L/S | yes (IC) | **no** (halves it) | reject as seat (long-only tilt instead) |
| momentum | yes (IC +0.069) | — (is the M in QVM) | only **gated** | keep gated satellite (no change) |
| growth | no (IC ≈ 0) | no | — | reject (short-value) |
| str (reversal) | short-horizon only, turnover-killed | no | — | reject |
| investment (CMA) | marginal (IC +0.021) | no (frac 0.73) | — | reject (subsumed by quality) |
| accruals | reversed (IC −0.017) | no | — | reject |
| size (SMB) | reversed (IC −0.107) | no | — | reject (large-cap conditioner only) |

---

## 7. Discipline / reproduction

- **PIT / no lookahead:** every signal uses only `datekey ≤ anchor` (prior-year fields `≤ anchor−300d`); STR/momentum shifted strictly before the forward window; realized returns are strictly after the anchor. The nsi recommendation is a **slow annual** signal (turnover 0.32) whose IC *rises* with horizon (0.064→0.095) — the opposite signature of the options-pod lookahead artifact (which spiked short-horizon). No same-window overlap exists by construction.
- **Survivorship-free:** Sharadar delisted names included for the dates they traded (avg 5,751/anchor vs ~500 survivor panels).
- **Winsorized L/S** (sector p2/p98) throughout — without it the low-vol / momentum short legs lie (the crushed-name bounce).
- **Net-of-cost + turnover** reported at 0/10/20 bps; per-regime; incremental (residualized) not standalone IC for the seat call.
- **Harness:** `python -m app.evals.equity_factor_expansion build` (caches the panel, ~10 min) then `... run` (all tests). Outputs `/tmp/efe.sum` + `/tmp/efe.json`. Additive module; does not modify `qv_pod.py` / `factor_library.py`.

**Bottom line:** the equity-factor axis is nearly exhausted (matching the pod work's "equity signals are redundant" finding), but **one genuine seat remains — net share issuance / buyback** — and folding it into QV at ~15% is a free, orthogonal, OOS-durable ~+4% lift to the leg that dominates the ensemble. The parent session decides whether to wire `qv_factor:v2`.
