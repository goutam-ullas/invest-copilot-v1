# Reverse-DCF implied-growth inflation — fix + validation results

**Status:** three env-gated channels, all default-OFF (byte-identical to the sealed kernel → the R1
forward-ledger seat is untouched). Prod-validated. RESEARCH-not-advice.
**Files:** `app/engines/expectations/expectations_inversion.py`, `app/evals/assumption_formation.py`,
tests `tests/test_expectations_inversion.py`, harness `scripts/ab_reverse_dcf_inflation_fix.py`.
**Artifacts:** `docs/forecasting/artifacts/reverse_dcf_*`, `r2_ab_reverse_dcf_gap_*`.

## The bug
The reverse-DCF (`expectations_inversion` / `build_pit_kernel`) prices per-share value but held share
count fixed, used a pure-Gordon terminal, and a fixed CAPM WACC — so a mature/premium name's whole
valuation premium was forced into revenue growth `g0` → structurally inflated `implied_5y_cagr`
(AAPL 23.5% vs ~8.8% consensus). This inflates the per-symbol baseline + absolute value-gaps (it
caused the R2 assumptions-researcher "systematically bearish" artifact). It does **not** affect
cross-sectional rank, so the R1 seat is unaffected.

## The three channels (each gated, default OFF, composable)
1. **`XE_INVERSION_BUYBACK_ENABLED`** — per-share bridge drifts the float over the horizon from the
   diluted-share series (mirrors `forward_model` terminal-share bridge). Buyback accretion has
   somewhere to go besides `g0`.
2. **`XE_INVERSION_EXIT_MULTIPLE_ENABLED`** — terminal value blends Gordon with a sector/ROIC/growth
   -tiered EV/EBITDA exit multiple (reuses `forward_model._sector_exit_multiple`). A quality name's
   richer terminal attributes to a durable multiple, not implausible growth.
3. **`XE_INVERSION_QUALITY_WACC_ENABLED`** — bond-proxy / betting-against-beta discount-rate
   compression for the mature-defensive residual, gated to mature-quality names and keyed on
   `(1−β)⁺` + a defensive-sector bonus (so growth/cyclical names get zero).

## Prod validation — real solver, all converged (artifacts `reverse_dcf_fix*`)
| Cohort | OFF → all-on | Verdict |
|---|---|---|
| Buyback-heavy premium (AAPL 23.5→15.5, META 20.6→12.0, MSFT 27.4→18.6) | −8pp | ✓ principled deflation |
| Calibrated counter-example AMZN 13.1→12.7 | preserved | ✓✓ critical non-regression |
| Hypergrowth NVDA 32.6→21.4 | sane vs 37% trailing | ✓ no over-correction (synthetic fear didn't reproduce) |
| Dilutive names (AVGO/AMZN/ORCL, share_g>0) nudge **up** under buyback | symmetric | ✓ correct sign |
| GOOGL: OFF non-invertible → exit channel **resolves convergence** | — | ✓ bonus |
| **Mature low-growth premium** KO 22.1→18.9, CSCO 29.1→22.0, TXN 32.4→24.7 | −2–7pp, still 4–10× realistic | ⚠️ **residual not resolved** |

**Fix #3 is real but small on prod data:** prod betas are compressed toward 1.0 (KO shows β=0.95, not
the textbook ~0.6), so the beta leg barely fires — the effect reduces to a ~50bps sector bonus for
consumer-defensive names (KO/PG/PEP/MO ≈ −1pp). It does **not** resolve the KO/CSCO/TXN residual.
Watch: stacking channels pushes already-declining names slightly negative (MO 5.1→−1.3%, arguably
correct since MO revenue is shrinking).

## R2 A/B — does the fix neutralize the researcher "bearish" artifact? (artifacts `r2_ab_*`)
Reprice the DCF at a *realistic* forward growth (researcher base, or trailing proxy) and measure the
value gap vs spot, OFF vs all-on. The bearishness is the inflated bar making realistic numbers look
overvalued.

| Mode | mean value_gap OFF → ON | mean bar_gap OFF → ON |
|---|---|---|
| **Researcher base (LLM, 5 clean names)** | **−50.1% → −16.3%** | −12.1% → **−1.7%** |
| Trailing proxy (14 names) | −33% → −4% (headline; ≈ −46%→−29% excl. the MMM proxy-artifact) | −9.7% → −3.6% |

The artifact is cut by ~2/3. The researcher is **not** actually bearish — it's *bullish* NVDA (base
51%), fair GOOGL (15.7%), mild-rich AAPL (8.8%); the fix corrects the bar so those reads land as
intended (GOOGL value_gap −80%→−22%). **Residual:** KO (−63%) and CSCO (−62%) stay bearish because
their bars stay ~19–22% — same unresolved cohort as the prod validation. (Proxy caveats: trailing
overstates the forward base for growth names (GOOGL/NVDA) and corporate-action distortions (MMM
spinoff → 41%); the researcher mode avoids both and is the higher-fidelity confirmation.)

## Verdict + next step
- **Fixes #1 + #2 are the workhorses** — solid, safe, validated. **Fix #3 is a marginal, correctly
  -targeted refinement** muted by prod betas; keep gated, don't oversell.
- Enabling all three on the absolute-level/per-symbol read paths cuts the researcher bearish artifact
  ~2/3 with no rank impact (gated OFF elsewhere). Recommended, pending the prod flag decision.
- **Open follow-up (v2):** the KO/CSCO/TXN residual is a terminal-multiple-**magnitude** issue (these
  trade richer than the sector-default exit multiple; the discount-rate channel is too weak to close
  it), *not* a growth/margin/buyback/discount-rate-level problem. A quality/duration premium on the
  **exit multiple** (not WACC) is the candidate.
