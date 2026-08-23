# NRI Cross-Border Product — Build Plan v1

**Date:** 2026-08-23
**Branch:** `claude/nri-product-v1` (worktree: `.claude/worktrees/nri-product`, branched from `main` @ `306927ef`)
**Status:** plan only — no implementation started.

Strategy context lives in three published assessments (fund-track assessment, the
four-layer product design, the ICP and go-to-market). This document is the
engineering plan and does not re-argue those conclusions.

---

## 1. What we are building, and why in this order

The product is a four-layer stack for Indian-origin investors resident in the
EU, UK and US:

| Layer | What it is | Regulatory position |
|---|---|---|
| Calculator | Free, single-purpose tax computation | Pure computation, no advice |
| Library | The fund research programme, published impersonally | Publisher-side, identical for all |
| Workbench | User-directed backtesting with anti-overfitting rails | User chooses; engine computes |
| Diagnostic | Paid, personalised cross-border position report | Tax and measurement, never securities advice |

**Build order is Calculator → Library → Workbench → Diagnostic**, and that order
is set by what blocks each one rather than by product logic:

- The **Diagnostic** is gated on legal counsel in two jurisdictions, and one of
  those answers may be no.
- The **Workbench** is gated on a commercial data licence — the century evidence
  currently rests on sources whose terms are written for non-commercial research,
  and a backtester is data redistribution by definition.
- The **Calculator has no blocker.** AMFI publishes Indian mutual fund NAV data
  publicly: a daily dump at `amfiindia.com/spages/NAVAll.txt` and a historical
  report endpoint at `portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx`,
  covering 38,000+ schemes back to April 2006.

That asymmetry is the single most important input to this plan. **Confirm AMFI's
terms of use before shipping**, but this is categorically different from the
licensing wall standing in front of the workbench.

---

## 2. Phase 0 — Foundations (est. 1 week)

### 0.1 Compliance perimeter, enforced in code

Build this first, before any user-facing surface. The fund corpus stamps every
artifact with `authority: {allocation: false, orders: false, trades: false}`.
The product needs the same discipline as a runtime boundary, not a convention.

- `services/api/app/compliance/perimeter.py`
  - `AUTHORITY = {"advice": False, "recommendation": False, "computation_only": True}`
  - `assert_no_recommendation(payload)` — rejects any client-facing payload
    containing recommendation language or a named-instrument suggestion.
  - Every response from a product route passes through it and carries the
    authority block.
- `services/api/tests/test_compliance_perimeter.py`

**The guard must be tested by making the thing it guards actually break.** A
prior lesson in this repo: a "mandatory" tradability guard that excluded 0.0000%
of names gave false assurance for months. The test suite must include payloads
that *should* be rejected and assert that they are, not merely that clean
payloads pass.

### 0.2 Migration

`services/api/app/migrations/versions/v20260823_0251_pfic_foundation.py`,
registered in `runner.py` (latest revision on `main` is `20260806_0250`).

| Table | Purpose |
|---|---|
| `amfi_scheme` | scheme code, name, AMC, category, ISIN, slug |
| `amfi_nav_daily` | scheme code, date, NAV |
| `pfic_calculation` | anonymous funnel record: inputs hash, result magnitude, corridor, created_at |

SQLite/Postgres dual compatibility per the migration template in `CLAUDE.md`.

---

## 3. Phase 1 — The Calculator (est. 3–4 weeks)

The acquisition wedge. Free, no account, no email required to see the result.

### 1.1 AMFI ingestion

- `services/api/app/engines/amfi_nav.py`
  - `refresh_scheme_list()` — parse the daily NAVAll dump into `amfi_scheme`
  - `backfill_nav_history(scheme_code, start, end)` — historical report endpoint
  - Returns `{"ok": bool, ...}`, never raises (repo convention)
- `services/api/scripts/backfill_amfi_nav.py`
- Scheduler job registered in `workers/scheduler.py` for the daily refresh only.
  History backfill stays a manual script.

### 1.2 The PFIC engine

`services/api/app/engines/pfic/` — pure computation, deterministic, no LLM.

- `holding_period.py` — lot construction from purchase dates and amounts,
  including SIP instalments as separate lots
- `excess_distribution.py` — the §1291 default regime: allocate the gain or
  excess distribution ratably across days in the holding period; the portion
  allocated to prior years is taxed at the highest rate in effect for that year
  and carries an interest charge; the current-year portion is ordinary income
- `elections.py` — comparison paths for QEF and mark-to-market treatment
- `result.py` — typed result with a full year-by-year derivation, so the number
  is auditable rather than asserted

> **This is the load-bearing correctness risk in the whole build.** The
> computation must be validated line-by-line against worked examples by a
> qualified US tax professional before the calculator is public. Publishing a
> wrong number to the exact audience whose trust the business depends on is the
> worst available outcome. Budget for this review explicitly; do not ship on an
> engineer's reading of the statute.

Tests: `services/api/tests/test_pfic_*.py`, including reviewer-supplied worked
examples as fixtures.

### 1.3 API

Added to the existing unauthenticated `public_router` in `routes/engines.py`
(already wired in `main.py` ahead of the authenticated router):

- `GET  /public/pfic/schemes?q=` — scheme search
- `POST /public/pfic/calculate` — returns the computation plus its derivation
  and the authority block from 0.1
- Rate limited; no PII stored; inputs hashed for the funnel record

### 1.4 Web

- `apps/web/src/app/tools/pfic/page.tsx` — public page, sitting alongside the
  existing public surfaces (`blog`, `methodology`, `glossary`)
- `apps/web/src/app/tools/pfic/[scheme]/page.tsx` — one static page per AMFI
  scheme, generated at build time. This is the programmatic SEO surface and the
  primary acquisition channel; it exists to answer the query the ICP is already
  typing.
- Result view shows the year-by-year derivation, not just a total
- Email capture appears **after** the result, never before it
- Design tokens per `globals.css`; no hardcoded colours (light/dark both)

### 1.5 Phase 1 exit criteria

- Tax reviewer signs off on the computation against worked examples
- `npx tsc --noEmit` clean; backend suite green
- Compliance perimeter tests prove rejection, not just acceptance
- Deployed with 200+ scheme pages indexed

---

## 4. Phase 2 — The Library (est. 2–3 weeks)

Publishing the existing fund research as impersonal, generally circulated
content. Mostly a rendering exercise over material that already exists.

- The frontier and its shape; the century evidence on real-wealth risk
- **The negative-results ledger** — everything tested and rejected. This is the
  differentiator and nobody else publishes it.
- Rebalancing policy evidence
- Identical for every reader, never selected per user. That property is what
  keeps it publisher-side, so it must be structurally impossible to personalise:
  no user-conditioned queries on library routes.

Reuses the `track-along` components (`BacktestEvidence`, `TrackAlongVerifiability`)
and `engines/evidence_ledger.py`.

---

## 5. Phase 3 — The Workbench (est. 6–10 weeks, BLOCKED)

**Do not start until the data licence is settled.** See §7.

User specifies weights, base currency, rebalancing rule, costs and residence tax
regime; the engine returns historical path, scenario stress, drawdown and
recovery, after cost and after tax.

The distinguishing feature is the anti-overfitting rail, ported from the fund
programme's own machinery:

- Pre-register the hypothesis before any result is displayed
- Persistent variant counter, with the significance consequence shown
- Out-of-sample split enforced by default, not offered as an option
- Multiple-testing correction applied automatically
- Negative-results ledger surfaced contextually — someone building volatility
  scaling sees that it passed 0 of 7 points in a frozen test *before* they
  discover it "works"
- Forward sealing: register a strategy and let it resolve prospectively

Engineering note: `app/fund_policy/` is one-shot research code producing sealed
artifacts. It is not a multi-tenant interactive service and should not be made
into one. Extract the computational kernels behind a new service boundary;
leave the research modules alone.

Hard design rule: **compute, never propose.** No ranking, no optimisation toward
a "best" portfolio, no default allocation, no implement button.

---

## 6. Phase 4 — The Diagnostic (est. 6–8 weeks, GATED ON COUNSEL)

The paid product. Full cross-border position ingestion, multi-holding PFIC,
reporting-obligation gaps, currency exposure, concentration measurement, all-in
cost. Generalises `fund_policy/owner_config.py` from one Dutch owner to a
configurable cross-border profile.

Not scoped further here: its shape depends on what counsel returns, and
scoping it before then would be wasted work.

---

## 7. Parallel non-code tracks — start these in week 1

These gate later phases and none of them are engineering. Starting them late is
the most likely way this plan slips.

| Track | Question | Gates |
|---|---|---|
| US securities counsel | Does a personalised cross-border tax and position diagnostic, sold for a fixed fee alongside an impersonal library, avoid being an investment adviser under the 1940 Act? | Phase 4 in the US |
| Indian counsel | Does a diagnostic that computes tax and exposure but recommends no security sit outside SEBI's advice definition for an NRI client, given the offshore exemption does not reach NRIs? | Phase 4 everywhere |
| Data licence census | What does a commercially licensed set that reproduces the century evidence cost annually? | Phase 3 |
| AMFI terms | Are the NAV feeds usable in a commercial product? | Phase 1 |
| Tax reviewer | Retain a US CPA/EA to validate the PFIC computation | Phase 1 exit |
| Accountant channel | Ten conversations with cross-border tax practices | Distribution, and it doubles as Phase 4 delivery capacity |

---

## 8. Pre-registered kill criteria

Set in advance, in the idiom the fund programme already uses.

1. **Calculator conversion.** If fewer than 15% of users who complete a
   calculation give an email, the wedge does not convert and the funnel needs
   rethinking before Phase 4 is built.
2. **Data licence.** If no compliant licensed dataset reproducing the
   decision-critical century evidence is available under an agreed annual
   ceiling, Phase 3 is cancelled — not deferred. The calculator, library and
   diagnostic still stand alone.
3. **US counsel.** If a personalised diagnostic requires adviser registration in
   the US, the US corridor ships calculator and library only, and Phase 4 goes to
   the UK and EU first.
4. **Tax review.** If the PFIC computation cannot be validated to the reviewer's
   satisfaction, the calculator does not ship. There is no partial-confidence
   version of a number people will act on.

---

## 9. Sequencing summary

```
Week  1     Phase 0  foundations + compliance perimeter
            (start ALL of §7 in parallel — these gate everything later)
Week  2-5   Phase 1  calculator: ingestion, engine, API, web, SEO surface
Week  5     GATE     tax reviewer sign-off  →  ship calculator
Week  5-8   Phase 2  library
Week  8+    Phase 3  workbench   [only if the licence gate cleared]
Week  8+    Phase 4  diagnostic  [only if counsel cleared]
```

Phases 3 and 4 are independent of each other and can run in either order, or
neither, depending on which gate opens first.

---

## 10. Repo conventions this plan follows

- `from __future__ import annotations` in every Python file
- Engine entry points return `{"ok": bool, ...}` and never raise
- Per-item fetches return `dict | None` and never raise
- All new behaviour behind env-var gates defaulting to the safe state
- Migrations dual-compatible with SQLite and Postgres
- Additive only — nothing in `fund_policy/`, `analyst.py`, `engines.py`,
  `runner.py` or `scheduler.py` is removed or reordered
- Design tokens only in the frontend; no hardcoded colours
