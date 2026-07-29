# Theme comprehension surface + emergence detector — build & findings

**Date:** 2026-07-29 · **Branch:** `claude/theme-discovery-build` (off `claude/exciting-dhawan-371e7c`)
**Status:** Build A **SHIPPED** (engine + gate + route + frontend, verified). Build B **BUILT + RAN** (ingest
in progress; detector + honest PIT backtest done). RESEARCH-not-advice; nothing here trades or sizes.
**Follows:** `multibagger-llm-analyst-and-theme-pod.md` (the frame) + `theme_forward_ledger.py` (the sealed
forward-selection track). This doc productionizes the **comprehension** half (§4 of that memo) and builds the
**deterministic emergence detector** (§5), leaving **selection/timing** to the forward-only ledger.

---

## Build A — comprehension discovery surface (GO, shipped)

The honest, deployable half: mapping a theme → its value chain → exposed pure-plays + NON-OBVIOUS
second-order "picks & shovels" is a **present-tense comprehension** task (cutoff-safe, validatable today),
not a historical prediction. Productionized behind a **mandatory verification gate**.

**Code**
- `app/engines/theme_engine.py` — `{ok}`-contract engine (env `THEME_ENGINE_ENABLED`, cheap Haiku, cached by
  theme+month). Orchestrates: `score_theme` (the prototype LLM map) → **(a) symbol-resolution** vs
  `sharadar_tickers` (the ~18% name↔ticker fix, reused from `theme_forward_ledger._resolve_symbols`) →
  **(b) mechanism fact-check** (batched Haiku vs real sector/industry, reused `_verify_mechanisms`) → assemble
  a surfaceable payload → persist (`theme_exposure_analyses`, migration `v20260729_0229`). **Never surfaces an
  unverified pick:** unresolved names are dropped, WRONG-mechanism names are hidden.
- `app/routes/engines.py` — `GET /engines/themes` (catalog) + `GET /engines/themes/{slug}` (full verified
  analysis; catalog-only to bound cost; show-don't-hide gating for Starter).
- `apps/web` — a **"Themes"** working-surface view (rail item + `components/themes/ThemesSection.tsx`): browse
  10 durable themes → drill into value-chain map (grouped by hop) + direct-exposure + second-order picks with
  mechanism, sized exposure, **crowded down-rank**, falsifiers, and a verification-gate transparency footer.
  Each name's "Examine →" opens the Brief (the capture-conviction loop). tsc-clean; preview-verified.
- Tests: `tests/test_theme_engine.py` (7).

**Real-data validation** (live Haiku run on prod, theme = "AI compute infrastructure", inspect the PICKS not
just aggregates — the memo's rule):
- Gate **caught 3 real mechanism errors** (the EME/ARE class): `CIS`→Software (claimed thermal/fluid), `SCCO`→
  Southern Copper (claimed as "Scotts Miracle-Gro"), `LSI`→a REIT — all flagged WRONG and **hidden**.
- **Dropped 1** unresolved hallucination (`PSLV`).
- **Fixed a real name↔ticker miss**: VIAVI→VIAV.
- **Surfaced genuine non-obvious names**: CEG/EXC/NEE (datacenter power), PWR (electrical infra), ON (power
  mgmt), APH (interconnect), KEYS/VIAV (test & measurement), MRVL (custom silicon).
- Gate rates: **5.3% hallucination, 15.8% mechanism-wrong** — inside the memo's measured 7–22% / ~20–30%
  bands. The 4 bad picks never reached the UI (verified in the preview: CIS/SCCO/LSI/PSLV absent).

**Verdict:** the plumbing + creative breadth work AND the gate makes the output trustworthy. Shipped.

---

## Build B — bulk EDGAR ingest → deterministic emergence detector

### B1. Bulk historical 10-K ingest (in progress, resumable)

`scripts/backfill_deep_filings.py --pool=docs --since=2010-01-01 --forms=10-K` on the Fly worker (SEC-polite,
PIT-safe: `published_at` = filing date; additive/upsert-only). This deepens the pre-2022 corpus that blocked a
real emergence backtest.

**ITEM_1_BUSINESS distinct filers/year — before → after (partial, ongoing):**

| year | before | after (partial) | | year | before | after (partial) |
|---|---|---|---|---|---|---|
| 2010–2014 | 0 | 5–8 | | 2019 | 29 | 39 |
| 2015 | 1 | 9 | | 2020 | 29 | 40 |
| 2016 | 1 | 10 | | 2021 | 31 | 42 |
| 2017 | 1 | 11 | | 2022+ | 400–1600 | (unchanged, already broad) |
| 2018 | 1 | 11 | | | | |

Each processed symbol gains its **full 2010→2026 history**, so a partial run is a *balanced per-year panel* —
exactly what the corpus-normalized detector needs. ~14 filings/symbol; ~3 min/symbol on the throttled worker,
so the full 2,072-symbol run is multi-hour and continues in the background (resumable via accession dedupe).
Re-run the backtest with earlier anchors once pre-2022 breadth is deep.

### B2. Detector (`app/engines/theme_emergence_detector.py`) — corpus-normalized, cutoff-safe

The load-bearing fix: **mention-FRACTION** = (# distinct filers mentioning a theme term that year) / (# distinct
filers with any filing that year), NOT the raw count — so a rising signal is real diffusion, not corpus growth
(the same mirage class as the micro-cap multibagger null). **No LLM in the loop ⇒ cutoff-safe by construction;
the `cutoff_leakage_diagnostic` guardrail is satisfied because no model is asked to "know" anything.**

Live signal on the current corpus (full history; `min_filers=30`; artifact
`artifacts/theme_emergence_detector_2026-07-29.json`): AI-compute leads (slope **0.030**, latest fraction
**0.31**, rising), cybersecurity rising (0.018), GLP-1 recent-doubling caught (ratio 2.0, small base). The AI
fraction ~doubled 2022→2026 (0.12→0.26) **after** normalization — a genuine diffusion signal. Tests:
`tests/test_theme_emergence_detector.py` (7).

### B2. PIT backtest (`scripts/backtest_theme_emergence.py`) — honest verdict: **inconclusive / forward-only**

Deterministic, survivorship-free (`sharadar_sep.closeadj`), strictly PIT (signal shifted before the forward
window; exposed universe = term-match on filings filed ≤ anchor). Anchors 2022-12-31 / 2023-06-30 / 2023-12-31;
horizons 18mo + 3y. Artifact: `artifacts/theme_emergence_backtest_2026-07-29.json`.

**Excess return vs the broad filing universe (equal-weight baskets):**

| horizon | rising-signal themes | not-rising themes | rising − not-rising |
|---|---|---|---|
| 18mo | **+2.0%** (n=18) | +17.1% (n=8) | **−15.1%** |
| ~3y  | **+12.2%** (n=18) | +49.1% (n=8) | **−37.0%** |

**Read:** rising-mention-fraction themes *did* beat the broad universe — but **not-rising themes beat them by
more**, so a rising fraction did **not** predict cross-theme outperformance in this sample. The 2022–23
top-performers were "not-rising"-in-text themes (Nuclear/SMR, Defense, Commercial space — e.g. Nuclear
+90%/18mo at the 2022 anchor), consistent with **filing-text mention lagging the price move** and the return
being dominated by **market beta** (broad universe was +41%/18mo, +116%/3y — a raging bull tape swamps any
selection signal).

**Why this is NOT a verdict (honest limitations):**
1. **Tiny, short, single-regime sample** — only 3 anchors, all 2022–23 (the only years with corpus breadth),
   ~26 theme-anchor observations, no bear regime.
2. **Beta swamp** — everything went up 2023–25; theme baskets hug the broad mean.
3. **Crude term-match universe** — GLP-1 (0–1 names) and Reshoring (3–8) are near-unmeasurable in
   ITEM_1_BUSINESS text; term precision/coverage limits the universe.
4. **Truncated horizons** — the "3y" exit from later anchors is the last close ≤ today (~2.5y realized), so
   long-horizon numbers are as-of-today, not fully matured.

⇒ **Honest state = forward-only / inconclusive** (matches the memo's §5 CONDITIONAL-GO, now with measured
numbers). The detector's *diffusion* signal is real and cutoff-safe; its value as a *return* predictor is
unproven and, in this thin window, unsupported. Re-run with pre-2022 anchors once B1 deepens the corpus, and
prefer the forward-only `theme_forward_ledger` for the selection claim.

**Hardened after the first run** (so a thin number can't be mistaken for a verdict): the backtest now has
(1) a **corpus-depth gate** (`--min-corpus`, default 500) that *refuses to run* until pre-2022
ITEM_1_BUSINESS coverage is deep enough — the thin-corpus 2022–23 run above is only reproducible with
`--min-corpus=0`; and (2) a `--universe=picks` mode that uses `theme_engine`'s **verified surfaced picks**
(fixing the empty term-match baskets for GLP-1/Reshoring) — the returns stay strictly PIT + survivorship-free
and the emergence signal stays cutoff-safe; only basket *composition* carries a documented present-tense
lookahead, which is why the honest selection arbiter remains the forward-only ledger, not this backtest. The
fair re-run fires automatically once B1 clears the gate:
`THEME_ENGINE_ENABLED=1 python scripts/backtest_theme_emergence.py --universe=picks --anchors=2016-12-31,2018-12-31,2020-12-31,2022-12-31`.

---

## What ships vs stays research
- **Ships (env-gated, additive):** the theme engine + routes + frontend Themes surface (Build A). The
  `theme_exposure_analyses` table exists on prod Neon (additive). *Not deployed* here (no `fly deploy`); the
  frontend dev-sample flag `NEXT_PUBLIC_THEME_DEV_SAMPLE` (default off) let the surface be preview-verified
  offline.
- **Research (not a product claim):** the emergence detector + backtest. Cutoff-safe and honest, but no
  validated return edge yet — forward-only until the ingest deepens history.
