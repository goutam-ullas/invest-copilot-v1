# Workbench Data Licence Census v1

**Date:** 2026-08-23
**Purpose:** establish exactly which data the backtesting workbench needs, which
of it is already usable commercially, and what a compliant replacement for the
rest must cover.

---

## 1. The headline finding

The build plan recorded the workbench as **blocked on a data licence**. Having
traced what the code actually reads, that is too broad. The blocker is narrower
and lands on one tier only.

| Tier | Purpose | Status |
|---|---|---|
| **Modern instrument history** (≈1990s–present) | Everything a user-facing backtester actually does: paths, drawdowns, rebalancing, costs | **Clear.** Already licensed or public |
| **Century history** (1870s–present) | Deep stress evidence, real-wealth failure modes, the inflation findings | **Blocked.** Non-commercial academic terms |

**A workbench over modern history is buildable now**, on sources the business
already pays for. Only the century layer waits — and the century layer is stress
evidence and narrative, not the thing a user manipulates.

---

## 2. What the code actually reads

Traced from `services/api/app/fund_policy/`, by the `source_id` values the
programme records against its own series.

| Source | Used for | Licence position | Commercial use |
|---|---|---|---|
| `market_price_daily` (Polygon) | Daily OHLCV for every listed instrument; 2.3M rows | Paid commercial subscription, already held | **Yes** |
| `fred_alfred` (FRED / ALFRED) | Rates, inflation, macro series, with release vintages | US Federal Reserve Bank of St. Louis; US Government work | **Yes** — verify per-series, a minority are third-party redistributions |
| `fiscaldata` (US Treasury) | Bill and bond yields | US Government, public domain | **Yes** |
| `ecb_data_portal` | Euro-area rates and inflation | Free reuse with attribution | **Yes** — attribution required |
| AMFI NAV feed | Indian mutual fund NAVs, 38,000+ schemes from 2006 | Public feed from the industry body | **Yes** — confirm terms of use |
| `macro_country_series` ← **JST Macrohistory** | Century-scale cross-country asset returns; the deep-history layer | Academic, non-commercial; citation required | **NO — blocked** |
| AQR data library | Commodities-for-the-long-run, trend factor returns | Informational/non-commercial | **NO — blocked** |
| Ken French data library | Factor returns for the QV work | Academic; commercial redistribution restricted | **NO — blocked** |

The three blocked sources sit almost entirely behind the *deep history* work
(D4), not the modern implementation work (D1/D3). That separation is what makes
a staged build possible.

---

## 3. What the workbench needs, by capability

| Capability | Data required | Available now? |
|---|---|---|
| Backtest a user-specified allocation over modern history | Daily/monthly total returns per instrument | **Yes** — Polygon |
| Rebalancing rule comparison (annual, bands, staggered) | Same | **Yes** |
| After-cost modelling | Spreads, fees; instrument expense ratios | **Yes** — Polygon + issuer data |
| After-tax modelling by residence | Tax rules, not market data | **Yes** — our own logic |
| Currency-base conversion | FX series | **Yes** — FRED/ECB |
| Cash/rates leg | Short rates | **Yes** — FRED/fiscaldata/ECB |
| Inflation-adjusted (real) results | CPI/HICP | **Yes** — FRED/ECB |
| **Century stress overlay** | Long-run cross-country returns | **No** — blocked |
| **Factor-tilted variants** | Long factor return series | **No** — blocked |

Everything in the first block is the workbench proper. Everything in the second
is context around it.

---

## 4. What a compliant replacement must cover

If and when the century layer is licensed, this is the specification. Do not
accept a dataset that fails any row.

| Requirement | Minimum |
|---|---|
| Coverage period | 1900 at the latest; 1870 preferred |
| Geography | At least 15 developed markets, not US-only — the single-country bias is the specific error the deep-history work exists to correct |
| Asset classes | Equity total return, long government bond, short bill, and a price index per country |
| Return basis | **Total** return including income, not price only |
| Currency | Local currency, with FX to a common base |
| Inflation | Matching CPI series per country, same vintage discipline |
| Frequency | Annual acceptable for the century layer; monthly preferred |
| Survivorship | Must include markets that closed or were expropriated — omitting them is precisely what overstates historical safety |
| Licence | Explicit commercial redistribution of **derived statistics**; ideally of charts and tables too |
| Revision policy | Documented, with vintages, so a rebuilt result can be reproduced |

**Candidate commercial sources to price:** the Dimson-Marsh-Staunton /
Morningstar long-run returns dataset (the closest direct substitute for JST's
coverage), Global Financial Data, and Macrobond. All three should be asked the
same question in writing: *may we publish statistics derived from your series in
a paid consumer product, and may we show them in charts?*

**Budget question for the owner:** the build plan's kill criterion says the
workbench is cancelled — not deferred — if no compliant set is available under
an agreed annual ceiling. That ceiling has not been set. It should be, before
quotes arrive and anchor it.

---

## 5. Immediate disposition

1. **Build the workbench now** on the cleared tier. It is the layer users touch.
2. **Confirm three terms in writing** — AMFI's feed terms, per-series FRED
   redistribution for the minority that are third-party, and ECB attribution
   wording. All three are expected to be fine; none should be assumed.
3. **Keep the century layer out** of anything user-facing until licensed. It
   already is: the library's derived frontier figures are gated off pending the
   same disposition.
4. **Price the three candidates** above and set the annual ceiling.

Nothing in step 1 depends on steps 2–4 completing.

---

*This census is an engineering trace plus commercial judgement, not legal
advice. Every licence position above should be confirmed against the actual
terms before relying on it — particularly the "yes" rows, where being wrong is
more costly than being cautious.*
