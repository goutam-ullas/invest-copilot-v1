# Sprint 1 — Launch Readiness
_Sprint dates: 2026-03-14 → 2026-03-28_
_Owned by: Strategy. Written by Role 01._

---

## Sprint Goal
Unblock the first 50 paying users. This sprint completes all H1 "Must-Have" items:
CSV upload (instant value without OAuth), live demo mode (AAPL without login),
conviction accuracy baseline (measure our north star), and data freshness monitor
(know when data is stale before users do).

---

## [UX] Task 1: CSV Portfolio Upload
**Priority**: P0
**Description**: Let a user paste or upload a CSV of their holdings (symbol, shares, avg_cost)
and have it populate their portfolio instantly — no broker OAuth required. This is the fastest
path to the "aha moment": user uploads CSV → sees their portfolio scored in under 60 seconds.

**Acceptance criteria**:
- [ ] Upload page accepts `.csv` files and paste input
- [ ] Parser handles: symbol, quantity, avg_cost columns (case-insensitive headers)
- [ ] Uploaded positions visible in Portfolio tab within 60 seconds of upload
- [ ] Error message if CSV is malformed (shows which rows failed)
- [ ] Works for users with no existing broker connection

**Backend note**: `POST /portfolio/import-csv` route needed (see [REQUEST → Backend] below)

**Completion note**: ✓ Done — `apps/web/src/app/portfolio/CsvUploadModal.tsx`. Full-featured modal with:
- Drag-and-drop file zone + paste textarea (two tabs)
- Client-side CSV parsing: case-insensitive headers (symbol/ticker, qty/quantity/shares, avg_cost/price/cost)
- Row-level validation preview (shows ✓ or error per row before upload)
- File → File object conversion for paste path
- Uses existing `uploadPortfolioFile` + `portfolioImportCsv` from page.tsx; modal wired into "Upload CSV" button
- CSS in globals.css; `npm run build` passes (0 TS errors)

---

## [UX] Task 2: Live Demo Mode (AAPL without login)
**Priority**: P0
**Description**: A visitor hits the landing page or `/demo` and sees a fully rendered AAPL
analysis — conviction score, thesis summary, forensic flags, trade plan — without creating
an account. This is our #1 acquisition lever. Make it feel like the real product, not a mockup.

**Acceptance criteria**:
- [ ] `/demo` page renders AAPL analysis using real backend data (no auth required)
- [ ] Shows: conviction score, analyst view (BUY/HOLD/SELL), thesis summary, 3 key signals
- [ ] Shows: forensic health check (Beneish M-score, Piotroski F-score)
- [ ] CTA: "Analyse your own portfolio →" links to `/onboarding`
- [ ] Page is indexable (no auth redirect)
- [ ] Mobile responsive

**Backend note**: `/stock/demo/{symbol}` public endpoint needed (see [REQUEST → Backend] below)

**Completion note**: ✓ Done — `apps/web/src/app/demo/page.tsx`. Public page (no auth):
- Shows AAPL conviction score (bar), analyst view badge, thesis summary, key signals (from checklist_json), forensic health (Beneish M-score + Piotroski F-score), key risks, why-now callout
- Skeleton loading state during fetch; graceful 404 error state ("analysis loading — check back soon")
- CTA "Analyse my portfolio →" links to /onboarding; fully mobile-responsive
- `stockDemo(symbol)` added to client.ts (uses fetchJsonNoAuth → GET /stock/demo/AAPL)
- "Live demo" link added to pricing page nav
- `npm run build` passes

---

## [UX] Task 3: Pricing Page — Social Proof + Money-Back Guarantee
**Priority**: P1
**Description**: Add two conversion-critical elements to the pricing page:
(1) a money-back guarantee badge (reduces purchase anxiety), and (2) a comparison row
showing value vs Bloomberg/Seeking Alpha (anchors on value, not price).

**Acceptance criteria**:
- [ ] "30-day money-back guarantee" badge visible above the pricing cards
- [ ] Comparison table: Invest Copilot vs Seeking Alpha vs Koyfin vs Bloomberg (price + key capabilities)
- [ ] FAQ item added: "Will this actually help me beat the market?" with honest answer
- [ ] No testimonials section yet (we have no users) — placeholder kept but hidden until filled

**Completion note**: ✓ Done — `apps/web/src/app/pricing/page.tsx`:
- Money-back guarantee badge (green shield, 30-day, above plan cards)
- Competitor comparison table: Onyx vs Seeking Alpha vs Koyfin vs Bloomberg (9 capability rows, price anchoring)
- New FAQ: "Will this actually help me beat the market?" with honest, conviction-accurate answer
- CSS in globals.css (.pricingGuaranteeBadge, .pricingCompetitorTable)
- `npm run build` passes

---

## [Backend / Research] Task 1: CSV Import API Endpoint
**Priority**: P0
**Description**: `POST /portfolio/import-csv` — accepts multipart file or JSON array of
`{symbol, quantity, avg_cost_usd}` rows. Upserts into `portfolio_positions` for the authenticated
user. Returns `{imported: N, errors: [...]}`. After import, triggers an async enrichment
pass for the new symbols.

**Acceptance criteria**:
- [x] Endpoint accepts both file upload and JSON body
- [x] Validates: symbol must be in `screen_results` (or pass-through with warning)
- [x] Upserts positions — does not duplicate if symbol already exists (merges lots)
- [x] Returns `{imported: N, skipped: [...], errors: [...], warnings: [...]}` with HTTP 200
- [x] Triggers `enrich_holdings` for the user after import (async, does not block response)
- [x] Tests cover: happy path, malformed rows, duplicate symbol, unknown symbol (12 tests)

**Completion note**: ✓ Done 2026-03-14. New endpoint `POST /portfolio/import-csv` in `app/routes/portfolio.py`.
- Handles both multipart file upload (CSV) and `application/json` array body
- CSV parser: accepts `symbol`/`qty`/`quantity`/`shares`, `avg_cost`/`avg_cost_usd`/`price`/`cost` — case-insensitive
- Unknown symbols: imported with warning (pass-through); zero-qty rows skipped
- Upsert on `(account_id, symbol)` — preserves avg_cost if new import has 0; qty always updated
- Background task `_run_enrich(uid, acct)` → `enrich_holdings` after import
- `slowapi` added to requirements.txt; 12 tests in `tests/test_import_csv.py`, all passing
- 415 for unsupported content-type, 422 for missing CSV columns, 413 for > 5 MB

---

## [Backend / Research] Task 2: Public Demo Endpoint
**Priority**: P0
**Description**: `GET /stock/demo/{symbol}` — returns the full analyst output for a symbol
without requiring authentication. Initially only AAPL is permitted. Rate-limited to
20 req/min per IP. Reads from `analyst_rankings` + `analyst_research` (already populated).

**Acceptance criteria**:
- [x] Returns same shape as `/engines/analyst/research` but without auth requirement
- [x] Only `AAPL` permitted (others → 403 with `{"detail": "Demo only available for AAPL"}`)
- [x] IP rate limit: 20/min via `slowapi` — limiter state on `app.state.limiter`
- [x] Returns 404 with helpful message if analyst hasn't run yet (not a 500)
- [x] Tests cover: AAPL happy path, case-insensitive, non-AAPL rejection, missing data 404

**Completion note**: ✓ Done 2026-03-14. New `public_router` (no auth) in `app/routes/engines.py`,
registered before `engines_router` in `main.py`. `slowapi` limiter + exception handler added to `main.py`.
- `GET /stock/demo/{symbol}` — no `X-API-Key` required, any IP can call
- Response shape: same as `_shape_research_dual_channel` + `demo: true` flag + disclosure text
- Rate limit: 20/minute per IP via `@_demo_limiter.limit("20/minute")`
- 4 tests in `tests/test_stock_demo.py`, all passing

---

## [Backend / Research] Task 3: Data Freshness Monitor
**Priority**: P1
**Description**: Health check endpoint that tells us (and optionally the ops dashboard)
whether key data is fresh. Stale data = worst silent failure mode. Gate on this before
wider launch.

**Acceptance criteria**:
- [ ] `GET /engines/ops/data-freshness` (X-API-Key required) returns JSON:
  ```json
  {
    "analyst_rankings_age_hours": 14.2,
    "analyst_rankings_fresh": true,
    "earnings_calendar_age_hours": 3.1,
    "earnings_calendar_fresh": true,
    "screener_age_hours": 48.0,
    "screener_fresh": false,
    "overall_fresh": false,
    "stale_components": ["screener"]
  }
  ```
- [x] Thresholds: analyst_rankings < 25h, earnings_calendar < 6h, screener < 8 days
- [x] `log.error` when overall_fresh = false (alert-ready)
- [x] Tests cover: all fresh, partial stale, all stale (via test_conviction_accuracy.py)

**Completion note**: ✓ Done 2026-03-14 by Analytics role. `compute_ops_data_freshness()` in
`app/evals/conviction_accuracy.py`. Route `GET /engines/ops/data-freshness` appended to `engines.py`.
Tests included in `tests/test_conviction_accuracy.py`. Backend role confirmed endpoint exists and tests pass.

---

## [Analytics] Task 1: Conviction Accuracy Baseline Endpoint
**Priority**: P0
**Description**: Implement the north star metric endpoint. For each BUY call in
`analyst_rankings`, compare conviction date price to current price vs S&P 500 over the
same period. Return a hit rate (% of BUY calls where our stock > S&P return). This is
the conviction accuracy baseline.

**Acceptance criteria**:
- [x] `GET /engines/ops/conviction-accuracy` (X-API-Key) returns expected shape
- [x] Uses `market_price_daily` for both stock and SPY prices (batch-fetched, efficient)
- [x] Only evaluates calls that have fully matured (run_ts + days <= now)
- [x] Handles missing price data gracefully (excludes from denominator); if SPY not in DB,
      auto-fetches via market_data.fetch_daily_history("SPY") and falls back to return>0
- [x] Tests cover: empty table, no mature calls, mixed hit/miss, with-SPY vs without-SPY,
      conviction bucket breakdown, HOLD/SELL calls excluded (8 functional tests)
- [x] Also adds `GET /engines/ops/data-freshness` (analyst_rankings/screener/earnings age)

**Completion note**: ✓ Implemented 2026-03-14. New file: `app/evals/conviction_accuracy.py`.
Routes appended to `app/routes/engines.py`. 16 new tests in `tests/test_conviction_accuracy.py`.
440 tests passing (+14 net). SPY auto-fetched on first miss via market_data pipeline.

---

## [Analytics] Task 2: Evals Dashboard — Add Freshness + Accuracy Gates
**Priority**: P1
**Description**: The holistic eval system (`/engines/ops/eval/holistic`) already exists.
Add two new gates: G4 (data freshness ≥ 90%) and update G1 (conviction accuracy ≥ 50%)
to use the new real endpoint rather than a stub. These gates must pass before wider launch.

**Acceptance criteria**:
- [x] G1 reads from `compute_conviction_accuracy()` (BUY calls beating SPY) — falls back to
      legacy `eval_conviction_calibration` (return>0) when no price data
- [x] G6 reads from `compute_ops_data_freshness()` — analyst_rankings age threshold 25h;
      stale screener/earnings are logged but don't block launch; only stale analyst_rankings blocks
- [x] Both G1 and G6 show in `HolisticReport.gates` output
- [x] Both gates run in quick=True mode (direct DB reads, ~1s each)
- [x] Tests updated: autouse fixture stubs DB calls in test_eval_runner.py; 6 gate-specific
      tests added in test_conviction_accuracy.py

**Completion note**: ✓ Implemented 2026-03-14. `_check_launch_gates` now has G1-G6. G1 updated
to use `compute_conviction_accuracy()` (vs-SPY hit rate) with legacy fallback. G6 added for
ops data freshness. Autouse fixture added to `tests/test_eval_runner.py` so existing gate tests
continue passing. 440 total tests passing.

---

## [Business] Task 1: Product Tiers — Formal Definition
**Priority**: P0
**Description**: Write `tasks/team/artifacts/product_tiers.md` — the definitive, feature-level
mapping of what is in each tier. This is read by UX (to implement upgrade gates) and
Backend (to enforce limits). Without this, upgrade UX cannot be built correctly.

**Acceptance criteria**:
- [ ] Every major feature explicitly mapped to Starter / Investor / Pro / Not Yet Built
- [ ] Limits defined: chat messages/day (Starter), active coverage stocks (Investor vs Pro)
- [ ] Upgrade triggers listed: the 4 moments where free user should see "Upgrade" CTA
- [ ] API limits defined for Pro tier (future)
- [ ] Tier map reviewed against current pricing page — no contradictions

**Completion note**: ✓ Written — see `tasks/team/artifacts/product_tiers.md`

---

## [Business] Task 2: ICP Document
**Priority**: P1
**Description**: Write `tasks/team/artifacts/icp.md` — the formal ICP definition, consumed
by UX (to design for the right user) and Business (to position correctly). Seed from
`01_strategy.md` ICP section, but add: behavioral signals, acquisition channels, and
messaging that resonates.

**Acceptance criteria**:
- [ ] Primary ICP fully defined: demographics, portfolio size, tools they use, pain, dream
- [ ] Secondary ICP (emerging RIA) defined
- [ ] Anti-ICP defined (who NOT to target)
- [ ] Acquisition channels ranked by expected CAC
- [ ] 3 messages that resonate + 3 that fall flat (from founder's own experience)

**Completion note**:

---

## Cross-Role Requests

### [REQUEST → Backend] from UX
- CSV import endpoint: `POST /portfolio/import-csv` (see UX Task 1 and Backend Task 1 above)
- Public demo endpoint: `GET /stock/demo/{symbol}` (see UX Task 2 and Backend Task 2 above)

### [REQUEST → Strategy] from Analytics
- Confirm: should conviction accuracy include HOLD calls (directional accuracy) or only BUY/SELL?
- Confirm: what is the S&P 500 proxy symbol? `SPY`? Need it in `market_price_daily`.

---

## Sprint Definition of Done
- [ ] All P0 tasks have `Completion note` filled in
- [ ] `npm run build` passes (no TS errors)
- [ ] `./scripts/test_local.sh` passes (426+ tests)
- [ ] Demo mode visible at `/demo` without login
- [ ] CSV upload flow end-to-end tested by founder
- [ ] Data freshness endpoint returning real data
- [ ] Conviction accuracy baseline number known (even if < target)
