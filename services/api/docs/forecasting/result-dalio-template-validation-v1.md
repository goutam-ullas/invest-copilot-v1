# Result — Dalio template validation on the JST macrohistory panel (v1)

**Run 2026-08-05** under the pre-registered protocol
(`prereg-dalio-template-validation-v1.md`, declared before the run; seed 12345,
1,000 country-cluster bootstrap draws). Eval: `app/evals/macro_template_validation.py`.
Panel: JST macrohistory, 18 countries, 1870–2020, **88 crisis onsets**
(87 ex-war). Full JSON: session scratchpad `jst_validation_results.json`.

**Epistemic status: descriptive calibration of the `macro_cycle_state` template
priors. NOT alpha validation. Nothing here admits any signal.**

## Verdict table

| Template element | Result | Verdict |
|---|---|---|
| T1a Credit runs up into crises | crisis +7.7pp/3y vs baseline +1.8pp, p≈0 (ex-war +7.9 vs +2.6, p≈0) | **VALIDATED** (direction + significance). Magnitude note: the panel-mean run-up is ~8pp — Dalio's "+20–25pp over 3y" is a SEVERE-BUBBLE marker, not the typical crisis; the engine's `bubble_pace_flag` at ≥20pp is correctly calibrated as an extreme-case flag |
| T1b Equities fall hard through crises | crisis-window 3y real return +5.8% vs +23.2% baseline, p≈0 | **VALIDATED** (direction). The "~50% average decline" is severe-case only — the panel-average crisis does NOT halve equities |
| T1c Output contracts | mean peak-to-trough −5.7% (ex-war −4.8%) | **VALIDATED** (≤ −2% criterion) |
| T1d "Lost decade" recoveries | median years to regain pre-crisis real GDP peak: **2.0** | **REFUTED as a typical-case claim.** The 5–10y lost decade describes the severe tail (1929, Japan-1990, 2008-class), not the median systemic crisis |
| T1e Debt/GDP RISES in the bust | mean Δ(credit/GDP) t..t+3 = **−1.3pp** (falls) | **REFUTED as a general law.** The denominator-collapse mechanism (US 1929–33: ~150→250% of GDP) requires depression-scale income collapse; the average crisis deleverages mildly instead |
| T2 Crisis EWIs (credit Δ3y / Hamilton gap) | AUC 0.624 [95% CI 0.581–0.668] / 0.624 [0.578–0.667]; service-proxy 0.546 [~0.5] | **PARTIAL.** CI excludes 0.5 → the direction is real, but the point sits BELOW the pre-registered 0.65 bar, far below BIS's in-sample 0.75–0.8 (short-sample, quarterly), and far below the ~0.87 house-admissibility bound. Confirms the program classification: **slow risk-state/covariate only — never a signal** |
| T3 Inflationary-vs-deflationary discriminator (PROXY) | 11/88 crises inflationary (max CPI ≥15% in t..t+3). Pre-crisis CA/GDP separates (AUC 0.74, p=0.007); prior-10y inflation separates (AUC 0.77, p=0.002; ex-war 0.85, p<0.001) | **PARTIAL support** for the risk-factor list (CA deficits + inflation history → inflationary type). JST lacks FX-debt share, Dalio's stated discriminator — untestable here by construction |
| T4 Beautiful-deleveraging condition | post-crisis windows: g>r episodes deleverage −5.8pp vs g<r −3.9pp — right direction, p=0.64 | **NOT VALIDATED** (directionally consistent, statistically indistinguishable at n=76; long rate ≠ effective rate on the debt stock is a construction weakness, declared) |
| T5 Dalio 2015 10-yr growth projections OOS | 20 countries, Jan-2015 vintage (recovered from two independent mirrors, char-verified) vs realized WB growth 2015–2024: **Pearson 0.65, rank corr 0.44, MAE 1.35pp, 50% within 1pp, 75% within 2pp, bias −0.2pp, range-hit 0/20** | **PARTIAL** (conservative reading of the declared criteria — see T5 section) |

## What this changes in the engine

1. The STDC/LTDC **asset-prior and severity strings must carry the
   severe-case-only qualifier** — the templates' quantitative severity claims
   (−50% equities, lost decade, debt-rises-in-bust) generalize ONLY to the
   depression tail, not to the average systemic crisis. (The classification
   labels already prevent signal use; this sharpens the research narrative.)
2. `bubble_pace_flag ≥ +20pp/3y` is confirmed as an extreme-tail threshold
   (panel crisis mean is ~8pp) — correct as designed, must never be read as
   "typical pre-crisis pace".
3. EWI states (credit acceleration, Hamilton gap) carry real but WEAK
   information (AUC ~0.62 honest, one-sided, 150y × 18 countries) — consistent
   with their hedge-sizing/covariate role and inconsistent with any
   trigger/timing use. The debt-service PROXY (credit×long-rate) is ~uninformative;
   a real DSR (BIS, 1999+) is the only version worth carrying forward.
4. The inflationary-crisis risk factors (external deficit + inflation history)
   earn a place in the external monitor's research framing (PARTIAL, proxy).

## T5 in full — the first out-of-sample scoring of the 2015 growth formula

Projections: the January-2015 "Productivity and Structural Reform" table
(20 countries, published as RANGES; both PDF mirrors archived in the session
scratchpad — El País 2015-01-24 mirror + economicprinciples.org 2015-06 Wayback,
character-identical). Realized: World Bank `NY.GDP.MKTP.KD.ZG` compounded
2015–2024 (~9.5 of the 10 projected years; includes COVID). Midpoints scored.

- **Versus his in-sample claims** (corr 0.81, 61% within 1pp, 90% within 2pp):
  out-of-sample degrades on every metric but stays real — Pearson 0.65,
  50%/75% within 1pp/2pp, MAE 1.35pp, near-zero aggregate bias.
- **Prereg ambiguity, resolved conservatively:** the criteria said "corr ≥ 0.6 →
  VALIDATED (with ≥50% within 1.5pp); corr ≥ 0.4 → PARTIAL" while the metric
  list named *rank* corr. Pearson (0.65) passes VALIDATED (and 11/20 = 55%
  within 1.5pp ✓); rank corr (0.44) reads PARTIAL. **The conservative reading
  governs: PARTIAL.**
- **The error structure is the finding:** systematically over-optimistic on EM
  (Mexico −3.5pp, Argentina −3.2, Thailand −2.5, India −2.3, Brazil −2.1) and
  over-pessimistic on the indebted European periphery (Hungary +2.0, Spain +1.8,
  Greece +1.8, Italy +1.6) — the indebtedness drag (1/3 weight) over-penalized
  post-crisis Europe, and the productivity component over-credited EM reform
  stories. China (+0.8) and the G7 core (US +0.5, UK −0.2, Japan +0.4,
  Germany +0.4, Russia +0.0) were good.
- **Published ranges hit 0/20** — realized growth landed inside Dalio's stated
  range for not one country. The point estimates carry information; the stated
  precision was severely overconfident. For the engine: the 10-yr growth
  formula's *structure* (demographics + productivity + debt drag) earns
  covariate-grade trust; its published confidence intervals earn none.

## Post-hoc observations (NOT pre-registered)

- The equity result (T1b) uses crisis-onset-aligned t..t+2 windows; it mixes
  pre-peak gains and understates peak-to-trough severity. A drawdown-aligned
  construction would read worse for crises — direction unchanged.
- The T2 AUC is likely biased DOWN vs the modern literature by annual
  granularity and the 1870–1913 era's noisier credit data; the ex-war split
  barely moves it (0.63), so wars are not the story.

## Honest limits

Current-vintage historical data (JST is a modern reconstruction — no true PIT);
onset dating conventions differ across chronologies; 18 advanced economies only
(no EM external-debt crises — the inflationary archetype is under-sampled at
n=11); cluster count (18) makes all CIs wide. None of these results authorize
historical-PIT claims for the live engine (which rejects historical anchors by
design).
