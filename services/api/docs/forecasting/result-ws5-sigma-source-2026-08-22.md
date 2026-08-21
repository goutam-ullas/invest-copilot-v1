# Result — the band's volatility source, at 100% coverage

**2026-08-22 · workstream 5 · zero LLM spend · nothing enabled, no verdict moved.**

## Why not the volatility already in the database

`forecast_distributions.idio_vol_daily` and `forecast_ledger.idio_vol_at_publish` look like the
obvious source — the XE pipeline computes them, and `at_publish` is point-in-time correct.
Measured coverage:

| column | populated |
|---|---:|
| `forecast_distributions.idio_vol_daily` | 13 / 204 |
| `forecast_ledger.idio_vol_at_publish` | 64 / 5,659 |
| **joined to the XE universe** | **11 / 98 (11%)** |

A band computable for one name in nine is not a band. If those columns ever fill in they are
the better source — genuinely idiosyncratic rather than benchmark-relative — and this module
should defer to them.

## What shipped, and the design point the coverage check surfaced

`app/engines/excess_vol.py` — sigma of daily **(name return − benchmark return)** from
`market_price_daily`.

**Excess, not total.** The scorer measures `excess_return_*`, so a band sized on total
volatility is too wide: it includes the market moves the excess return has already removed.
Sizing the band on the volatility of the same series the scorer uses is the only internally
consistent choice. I would have used total vol had the coverage check not forced the question.

Returns `None` rather than a default when history is short — `verdict_band` is built to accept
that, and an absent band is honest where an invented one is not.

## Measured on the live universe

**Coverage 98/98 (100%).** SPY history runs 1998-01-01 → 2026-08-19.

| | 365-day band |
|---|---:|
| p10 | ±23.5% |
| median | ±35.3% |
| p90 | ±57.4% |

Narrowest: SO ±19.8%, KO ±20.1%. Widest: AMD and APP, both at the ±60% cap.

Against a **single fixed ±10%** in the derivation and **±5%** in the scorer. At a one-year
horizon the fixed bands are wrong by a factor of 2–6 for essentially every name.

### An independent check on the whole diagnosis

At three months this source implies a median band of roughly ±11–13%. Measured separately from
1,659 realised outcomes, the band capturing 50% of |excess 3m moves| is **±11.2%**. Two routes —
forward from price history, backward from scored results — same answer. That is a reason to
trust both, and it is the first corroboration this workstream has had.

## An instrument defect, the fourth today

The first version of `_closes` used `ts::date`, `now()` and `CAST(:x AS interval)` — all
Postgres-only. On SQLite the query threw, returned `{}`, and **the three tests expecting `None`
passed for entirely the wrong reason** while the three expecting a value failed. Half a suite
green against a module that was never executed.

The SQL is now dialect-portable, with the cutoff computed in Python. All six tests pass, and
they now exercise the module rather than its exception handler.

Today's four, all the same shape: `set_channels` skipping a missing channel silently,
`sabotage()` testing the baseline instead of the channel under test, a test that could not tell
code from prose, and a suite passing on an exception path. **An instrument that cannot fail has
not been shown to work** — and three of these presented as clean passes.

## Standing

Nothing wired. `_HOLD_HIT_BAND`, `_VIEW_BAND_PCT` and `LA_RECONCILE_VERDICT` are unchanged and
no verdict has moved. The remaining step is to pass this sigma into the scoring path, which
changes recorded hit rates — a re-definition, not an improvement, and the 1,659 rows scored
under the old band cannot be silently re-scored alongside rows scored under the new one.
