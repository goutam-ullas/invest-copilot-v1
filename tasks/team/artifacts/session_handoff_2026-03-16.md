# Session Handoff — 2026-03-16

## Where We Left Off

User reviewed UAL analysis on test account (goutam.ullas@gmail.com) and found the research panel
far below the bar for top-tier investment research. This session diagnosed all root causes.
**No fixes have been implemented yet.** This document is the complete starting point for the next session.

---

## What Needs to Be Built: Research Panel Quality Fix

The goal: every stock analysis must read like an investment bank research note — specific numbers,
named risks, sector comparisons, plain-English explanations a non-financial user can act on.

---

## The 5 Problems (Diagnosed, Not Yet Fixed)

### 1. Thesis is one line — no investment case
**Symptom**: Shows `"- NEUTRAL: Valuation: undervalued."` — one sentence, no bull/bear, no context.
**Root cause**: LLM returned thin output triggering `_build_structured_thesis()` fallback in
`services/api/app/engines/analyst_modules/evidence.py:37-114`. That fallback only outputs a
valuation sentence.
**Fix needed**:
- Strengthen the LLM prompt (`analyst.py:2926-2975`) to require bull case, bear case, why-now,
  and plain-English summary even on thin data
- Replace `_build_structured_thesis()` with a richer paragraph fallback that uses whatever
  signals are available (sector momentum, valuation gap, forensic score, conviction direction)
- Thin detection threshold at `evidence.py:203-245` — a one-line response < 120 chars triggers fallback

### 2. Financial signals all "unknown (30%)"
**Symptom**: Balance sheet, Revenue trend, Guidance, Profitability/FCF all show `"unknown (30%)"`.
**Root cause**: UAL has fewer than 3 historical data points in `company_facts` table
(threshold: `ANALYST_FACTS_MIN_POINTS = 3` in `analyst.py`). Signal derivation can't run,
falls back to `"unknown"` with 0.30 confidence — and that internal confidence value gets
rendered directly to users.
**Fix needed**:
- Lower fallback threshold — if 1-2 data points exist, derive directional signal with lower confidence
- Hide the "(30%)" confidence number from users — show "Insufficient data" instead, or omit the row
- For signals the LLM can derive from filing text (guidance, balance sheet language), use LLM
  extraction even without XBRL numerical points

### 3. Risk boilerplate leaking to users
**Symptom**: Risk Factors shows `"Key thesis risks were not explicitly extracted; treat conviction as provisional."` — an internal system message shown as if it's real analysis.
**Root cause**: `risk_bullets[]` came back empty from LLM; the fallback message in
`analyst_modules/evidence.py:215-227` is a developer-facing placeholder, not user-facing content.
Same text appears in Thesis Monitoring / "Thesis fails if:".
**Fix needed**:
- Replace the fallback with a graceful UI-friendly message: e.g. `"Risk analysis pending — re-run will update shortly."`
- OR: derive generic sector-appropriate risks from the available signals (e.g. for airlines:
  fuel cost exposure, demand cyclicality, leverage — even if not LLM-extracted)
- Never surface internal system messages to end users

### 4. Four tabs stuck on "Loading..." forever
**Symptom**: Investment Case, Financial Health, Upcoming Events, Company Intel tabs all show
a spinner and never resolve.
**Root cause**: Each tab calls a separate API endpoint that returns null/404 for UAL:
- Investment Case → debate agent endpoint (Phase 7A, currently disabled)
- Financial Health → `GET /forensic/UAL` (forensic signals not computed for UAL yet)
- Upcoming Events → `GET /earnings/UAL/preview` + `GET /catalysts/UAL`
- Company Intel → `GET /knowledge/UAL`
Frontend has no empty-state handling — null response → stays on spinner forever.
**Fix needed**:
- Frontend: each tab needs a graceful empty state: `"Analysis not yet available. Check back after the next scheduled run."` — NOT an infinite spinner
- Backend: ensure forensic, earnings, and catalyst endpoints return a clean empty response
  (not 404) when no data exists, so frontend can distinguish "no data" from "API error"

### 5. Left-panel metrics mostly "—"
**Symptom**: FCF Yield shows 0.0% (wrong), MKT CAP, BETA, 52W HIGH/LOW, EXPECTED RETURN,
EPS BEATS, GROWTH VS PEERS, FWD EPS GROWTH all show "—".
**Root cause**:
- Market data fetch failures (Finnhub API timeout or UAL not in screener top-50 universe)
- Beta requires rolling SPY correlation — only computed if price history exists in `market_price_daily`
- 52w high/low requires at least 252 trading days in `market_price_daily`
- Market cap = price × shares outstanding — shares come from `company_facts`, may be missing
- Expected return, EPS beats, growth vs peers — all depend on secondary engines not yet run for UAL
**Fix needed**:
- Compute mkt cap from price × `company_facts` shares outstanding as fallback
- Compute beta from `market_price_daily` rolling 52-week vs SPY correlation
- Derive 52w high/low directly from `market_price_daily` time series (don't rely on API field)
- FCF Yield: fix calculation — UAL has significant FCF; 0.0% is wrong (likely dividing by wrong base)

---

## Key Files To Read Before Starting

| File | Why |
|---|---|
| `services/api/app/engines/analyst_modules/evidence.py` | Thesis + risk fallback logic |
| `services/api/app/engines/analyst.py` lines 2926-2975 | LLM prompt for analyst |
| `services/api/app/engines/analyst.py` lines 2583-2668 | Signal merging |
| `services/api/app/routes/engines.py` lines 1148-1194 | API response shaping |
| `apps/web/src/app/portfolio/` | Stock panel + tab components |
| `apps/web/src/lib/client.ts` | API call functions |
| `apps/web/src/lib/types.ts` | AnalystResearch type shapes |

---

## What Was Completed This Session (Before This Task)

### Pricing page (all deployed to prod):
- Investor: $15/mo → $19/mo ($15/mo annual, $180/yr)
- Pro: $79/mo → $49/mo ($35/mo annual, $420/yr)
- Headline: "Institutional-grade equity research. Built for your portfolio." (consistent tagline)
- Nav buttons: plain text links (no background), only "Get started" is a solid button
- Removed: money-back guarantee section, Netflix comparison, Seeking Alpha comparison
- Files: `apps/web/src/app/pricing/page.tsx`, `apps/web/src/app/onboarding/page.tsx`,
  `apps/web/src/app/globals.css`

### Demo page rewrite (deployed, commit `902ebef`):
- Replaced live `stockDemo("AAPL")` API call with rich hardcoded `DEMO_DATA`
- Professional AAPL investment thesis: BUY / Conviction 72 / Target $265 (+16%)
- 10 sections: verdict, thesis + why now, scenarios (bear/base/bull), bull & bear cases,
  scorecard, key metrics, financial signals, SEC evidence quotes, forensic health, falsifier
- File: `apps/web/src/app/demo/page.tsx`

---

## Current State

- **Branch**: `main`
- **Last commit**: `902ebef` — "Fix research panel quality: broken tabs, missing metrics, thin thesis, bad fallbacks"
  *(Note: that commit message was from a previous attempt — the actual fixes listed above are NOT yet in code)*
- **Test suite**: 860 passed, 2 pre-existing failures (ignore)
- **Backend deployed**: `https://api-morning-silence-6501.fly.dev`
- **Frontend deployed**: Vercel (auto-deploys on push to `main`)
- **Ops API key**: `letmechoosealongrandomstringthatnoonecanguess`

---

## Suggested Implementation Order for Next Session

1. **Read** `analyst_modules/evidence.py` fully — understand thesis + risk assembly
2. **Fix risk boilerplate** — smallest, highest trust impact. Replace fallback text in
   `evidence.py:215-227` with user-friendly message. 30 min.
3. **Fix loading tabs** — frontend empty-state for null tab responses.
   Read the stock panel component first. 45 min.
4. **Fix left panel metrics** — derive mkt cap, beta, 52w from available DB data.
   Read `analyst.py` market data section (~3400-3450). 1 hr.
5. **Strengthen thesis** — improve LLM prompt and `_build_structured_thesis()` fallback.
   Largest impact but most complex. 2-3 hr.
6. **Fix financial signals** — lower min-points threshold, improve LLM text-based extraction.
   Depends on understanding signal pipeline fully. 1-2 hr.
7. **Run tests** after each change: `cd services/api && PYTHONPATH=. python -m pytest tests/ -q`
8. **Deploy**: `git push origin main` (Vercel auto-deploys) + `flyctl deploy --remote-only`
9. **Re-run UAL analysis** to verify output quality improvement (need user-portfolio analyst trigger)
