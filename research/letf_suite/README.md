# TQQQ / SQQQ — end-of-day system for risk-adjusted return

Ten EOD rules (momentum + mean reversion, long and short) trading only **TQQQ** (3x long
Nasdaq-100) and **SQQQ** (3x short), combined into one volatility-targeted book.
**Objective: Sharpe, not total return.**

Report: `out/report_ra.html`.

## Headline — walk-forward, 1981–2026 (45.5 years)

| | CAGR | Vol | Sharpe | Sortino | Calmar | Max DD |
|---|---|---|---|---|---|---|
| **Suite portfolio @15% vol** | **16.8%** | 16.3% | **0.80** | 1.02 | 0.60 | **−28.1%** |
| Best single rule (M3) | 14.1% | 14.6% | 0.71 | 0.64 | 0.45 | −31.3% |
| Nasdaq index 1x | 13.8% | 25.0% | 0.49 | 0.65 | 0.17 | −82.9% |
| TQQQ held | 13.4% | 74.5% | 0.49 | 0.65 | 0.13 | −100.0% |

Higher return than either reference line at a fraction of the risk. Turnover 9.1×/year,
long 90% of days, short 10%, average position size 29%.

## Method

Every strategy is the same two-part object:

```
position = direction(indicators) × risk_sizing(realised volatility)
```

- **Direction** — momentum or mean reversion read from ROC, velocity, acceleration and
  moving averages on the *underlying index*, never on the leveraged fund.
- **Sizing** — exposure inversely proportional to realised volatility. Variance drag scales
  with the square of leverage, so cutting size in high-vol regimes raises compounded return
  *and* lowers volatility at once.
- **Book-level sizing** — the ten rules disagree and sit flat at different times, so the
  blend runs at much lower vol than any member and is scaled back up to target. Most of the
  Sharpe comes from here.

**Execution**: signal formed at the close of day *t−1*, executed at that close, earns day
*t*'s return. 5bp one-way; a TQQQ→SQQQ flip pays twice. Idle cash earns 3-month T-bills.

## Walk-forward discipline

No parameter is chosen over the full sample. At each rebalance the optimiser sees only the
trailing 10 years, scores all 27 parameter combinations per rule by Sharpe, takes the
winner, and trades it for the next 2 years — 23 re-optimisations, first trade 1981.

Robustness (all in `wf_robustness.py`):

| Test | Result |
|---|---|
| 9 harness configs (train 8/10/15y × step 1/2/3y) | Sharpe 0.66 – 0.80 |
| Selection metric: Sharpe / Sortino / Calmar | 0.80 / 0.82 / 0.80 |
| Costs 0 → 50bp one-way | 0.83 → 0.55 |
| 200 random 6-of-10 rule subsets | median 0.76, min 0.60, 99% above 0.60 |
| Sub-periods | beats the index on Sharpe in all four, incl. 2010–2026 real prices (0.97 vs 0.85) |

## The data question

TQQQ/SQQQ launched **2010-02-11**. To span more than one regime the series is built in
three layers: real dividend-adjusted fund closes from 2010; simulated daily-reset mechanics
on the real Nasdaq-100 from 1986 (`3 × index − financing − fees`, financed at DTB3); and the
Nasdaq Composite chained on before 1986 (weakest leg). Validated against the real funds over
the 16-year overlap: correlation **0.9975 / 0.9983**, realised beta **+2.93 / −2.94**.

## Files

| File | Purpose |
|---|---|
| `audit.py` | 17 correctness checks — lookahead, execution lag, turnover, fidelity. **Run first.** |
| `data.py` / `synth.py` | FRED + FMP fetch; builds and validates the 55-year fund series |
| `indicators.py` / `helpers.py` | ROC, velocity, acceleration, MAs, z-score, vol; deadband, min-hold, short gate, vol scaling |
| `suite_ra.py` | **The ten risk-adjusted strategies** + parameter grids |
| `walkforward.py` | Walk-forward optimiser, portfolio construction, metrics |
| `wf_robustness.py` / `wf_tables.py` | Harness, metric, cost, sub-period and subset tests |
| `charts_ra.py` / `make_report_ra.py` | Charts and the HTML report |
| `backtest.py` | Execution engine |
| `strategies.py` / `strategies_naive.py` / `run.py` / `run_robustness.py` / `make_report.py` | Earlier total-return study (`out/report.html`), kept for the data-construction detail |

## Running

```bash
cd research/letf_suite
../../services/api/.venv/bin/python audit.py
../../services/api/.venv/bin/python walkforward.py
../../services/api/.venv/bin/python wf_robustness.py
```

Needs `FRED_API_KEY` and `FMP_API_KEY` (read from `services/.env`), plus pandas, numpy,
matplotlib. Data caches after the first run. `wf_robustness.py` takes a few minutes.

## Scope

Research code and a historical measurement, not investment advice; a walk-forward backtest
is still not a forecast. All figures are pre-tax — at 9.1× turnover this is a short-term
gains machine and the after-tax ranking could differ materially. Pre-2010 results assume
trading a fund that did not exist, at 5bp, with no halts or borrow limits.
