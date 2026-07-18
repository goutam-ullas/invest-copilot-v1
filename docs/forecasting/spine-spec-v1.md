# Deterministic Forecasting Spine — Spec v1 (FROZEN 2026-07-18)

The frozen, survivorship-free-validated deterministic spine. **This is the BASELINE the LLM "find-alpha"
judgment layer must beat.** All zero-LLM, PIT, validated on Sharadar SFA (survivorship-free, ~25y, ~5,700 names,
PIT fundamentals). Full working journal: `structured-real-economy-engine.md`.

---

## 1. The spec (LOCKED)

**Within-sector selection signal** (per name, per anchor; z-scored within (anchor, sector)):

```
QV_core        = 0.5 * z(quality) + 0.5 * z(value)
   quality     = z-avg of { gross_profit/assets, ROE, ROIC }         (Novy-Marx GP/A + profitability)
   value       = z-avg of { ebitda/EV, FCF/mktcap, 1/PS, 1/PE }       (cheapness composite)

SIGNAL         = QV_core + (WM * z(momentum)  if TRENDING else 0)      (trending-gated momentum satellite)
   momentum    = 12-1 total return (trailing 12m, skip last ~21-30d)
   WM          = 0.30                       (WM-insensitive across 0.2-0.5)
   TRENDING    = VIX at anchor < its trailing-5y mean   (PIT, low-vol/calm-market gate)
```

- **PIT discipline:** SF1 `datekey` <= anchor (as-reported ART dimension only, never restated MR*); prices <= anchor.
- **Construction:** sector-neutral (rank within sector); **WINSORIZE forward returns at sector p2/p98 — MANDATORY**
  (survivorship-free fat tails otherwise flip momentum/lowvol Sharpe negative — a measured trap).

**Cross-sector overlay (SEPARATE sleeve, NOT blended into QV):**
```
Layer A  = macro-factor cross-sector tilt (macro_factor_tilt, live in prod)
           with CREDIT-CRISIS GUARD: weight -> ~0 when credit-spread z > 1.5 AND persistent
           (prior anchor's credit z > 0.8). A shock-HEDGE, not a Sharpe enhancer for the equity book.
```

**Deployable universe / weighting:** mid+mega caps (the edge lives in MID-caps; micro is untradeable). Prefer
**liquidity-weighted** (by ADV), not equal-weight, for realistic deployment.

---

## 2. Deployable BASELINE (the number to beat)

Honest, capacity-aware — NOT the equal-weight full-universe headline (which is small/mid-cap + diversification
inflated). Net-of-cost, survivorship-free.

| Construction / scale | QV Sharpe | QV + trending-gated momentum |
|---|---|---|
| equal-weight, deployable top-2000, monthly (295 anchors) | ~0.6-0.85 | **~0.77-0.90** (63d clean read 0.77) |
| full-universe equal-weight (headline, NOT deployable) | 1.28 | 1.48 |
| full-universe LIQUIDITY-weighted | 1.03 | — |
| full-universe CAP-weighted (mega-tilted) | 0.57 | — |
| cap-weighted + market-impact @ $1B AUM | ~0.21 | — |

**BASELINE (what the alpha layer must beat), risk-adjusted, net, walk-forward, survivorship-free, in the
DEPLOYABLE universe:**
- **Small AUM (<~$200M, liquidity-weighted): ~0.8-1.0 Sharpe** (QV + trending-gated momentum).
- **Institutional AUM ($1B+, cap-weighted, net of impact): ~0.3-0.6 Sharpe.**
- Mid-cap-concentrated; capacity binds ~$1-5B; QV+gated-mom maxDD ~ -4% to -12% (deployable), Calmar ~1-2 small AUM.

---

## 3. PROVEN (survivorship-free, don't re-litigate)

- Value + momentum + quality are REAL across 25y / 7 regimes (deep_backbone) — not recent-window artifacts.
- QUALITY is the strongest single factor + the defensive anchor (positive in all 7 regimes; carries the GFC where
  value traps).
- QV core beats any single factor; **QV + TRENDING-GATED MOMENTUM beats QV on BOTH Sharpe and maxDD** (P3.2 @40
  semi-annual; C2 confirmed @295 monthly, both held-out halves).
- Layer A macro tilt is robust in aggregate + beats momentum cross-sector + SHINES in COVID, but FAILS at credit-
  crisis onset (GFC beta-map inversion) -> guarded overlay only.
- The edge is HUMP-shaped in size (peaks mid-cap), capacity-limited, and weakest in MEGA-caps.

## 4. REJECTED (falsified — do not revisit as-is)

- Layer A blended INTO the QV selection L/S (dilutes; sector-neutral construction demeans away its cross-sector axis).
- Regime value/quality MIX-TILT (static 50/50 QV unbeaten).
- UNGATED momentum / momentum in every regime (hurts — worse than QV at all horizons; the trending gate is the unlock).
- Accruals (reversed survivorship-free), standalone size / small-cap premium (reversed survivorship-free),
  FITTED regime-conditioning (falsified 4x: S3, Sprint-1, regime-gate, mix-tilt) -> conditioning must be a RULE on
  OBSERVABLE PIT state, never fitted coefficients.

## 5. Modules banked

`sharadar_ingest` · `deep_backbone` · `factor_library` · `factor_blend` · `factor_confirm` · `macro_deep_validate`
· `regime_qv_engine` · `two_sleeve_engine` · `momentum_satellite` · `qv_decomp` · `qv_capacity` · `c2_monthly_power`
(all in `services/api/app/evals/`).

## 6. Handoff to the FIND-ALPHA stream

The deterministic spine is **modest-strength SMART BETA** — purchasable factors (~0 alpha vs the factor zoo). The
edge-over-Street must come from the **LLM JUDGMENT LAYER on top of this FROZEN spine** (expectations-realism,
judgment-not-prediction, cutoff-clean). Aim it especially at the **MEGA-CAP, high-capacity space where the
deterministic edge is weakest (~0.6)** but qualitative judgment on large, well-covered names may still add.

**Success criterion for the alpha layer:** beat the Section-2 deployable baseline — risk-adjusted, net-of-cost,
walk-forward, survivorship-free, in the deployable universe — with a memorization firewall (LLM never sees/outputs
price; cutoff-matched models on historical text) so any lift is real skill, not training leakage.
