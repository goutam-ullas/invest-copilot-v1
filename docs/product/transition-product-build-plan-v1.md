# Transition Product — Build Plan v1

**Date:** 2026-08-24
**Branch:** `claude/transition-product` (worktree `.claude/worktrees/transition`)
**Forked from:** `claude/nri-product-v1` @ `5bcbed87` — which carries `main` plus the
compliance perimeter, workbench, diagnostic and cross-border tax work.
**Backup:** `main` is untouched and remains the live dawo.ai. This branch never
merges back into it.

The product this builds is defined in *The Transition Problem*. In one line:
**nobody helps you get from the portfolio you accidentally have to the one you
would choose, and that path — not stock research, not a tax number — is the
product.**

---

## 1. Fork strategy

This is a fork, not a feature branch. Both products run at once until one wins.

| | Existing (backup) | New |
|---|---|---|
| Branch | `main` | `claude/transition-product` |
| API | `api-morning-silence-6501` (Fly) | **new Fly app** |
| Web | current Vercel project → dawo.ai | **new Vercel project**, separate domain |
| Database | current Neon | **new Neon branch or database** |
| Merges back to main | — | **Never** |

The separate database matters more than it looks. Cutting tables and reshaping
the portfolio model is destructive, and doing it against the live database
removes the backup you just went to the trouble of keeping.

---

## 2. What the product is

One object — **the plan** — and everything is a view of it at its current stage.

```
  your position  →  the choices  →  compare  →  your target  →  the path  →  tracking
     (ingest)       (the ladder)   (workbench)   (you author)    (tax-aware)   (revisit)
```

That linearity is the answer to "disjointed surfaces". The current product is a
set of tools behind tabs; this one is a single progression that a user re-enters
where they left off.

Stock research hangs off the first step rather than sitting beside the flow: any
holding in your position can be opened for the full Lead Analyst read. Depth is
available everywhere it is relevant, without becoming a destination that competes
with the path.

---

## 3. The cut

Measured before deciding. Backend engines total **259 files / 175,520 LOC**;
`fund_policy` is a further **459 files / 154,248 LOC** of research. The frontend's
`symbol/` directory alone is **37,545 LOC**.

### 3a. Cut entirely

| What | Weight | Why |
|---|---|---|
| Screener, sector, macro, theme engines | ~16,300 LOC | Idea generation. The new product does not help you find things to buy. |
| Opportunities / ideas feed (backend + `opportunities/`) | ~2,300 LOC web | Same. Also the component most likely to be read as recommending securities. |
| `canvas/`, `artifacts/`, `studio/`, `board/`, `book/` | ~8,700 LOC web | Experimental surfaces with no role in the flow. |
| `sectors/`, `markets/`, `macro/` web components | ~3,100 LOC web | Market commentary. Not part of the decision. |
| Investigations, deploy, evals, ops surfaces | — | Internal tooling; keep in `main`, not needed here. |

### 3b. Demote — keep the engine, remove it from the main flow

| What | Weight | New role |
|---|---|---|
| Track-Along | ~1,350 LOC web | Evidence that the research is real. Moves into the library rather than being its own destination. |
| Copilot | ~14,200 LOC | Kept, re-scoped to your position, your holdings and the allocation evidence. Per-symbol depth stays available; what goes is the tooling that served browsing and idea-generation. |

### 3b-bis. Stock research stays — as depth on a holding, not a separate destination

The Lead Analyst (~25,100 LOC with `analyst_tools`) is the most differentiated
thing in the existing product and it **stays a live path**. What changes is where
it hangs.

Today it is a research tool with a search box: point it at any ticker. In the new
product it is **depth on a position you already hold** — the plan has holdings,
any holding can be examined, and the research is a view of that holding rather
than a separate tab.

That is coherent rather than bolted on, because it serves the actual decision.
*"Should I sell down this employer stock"* is informed by *"is this company
any good"*, and refusing to answer the second question while asking someone to
act on the first would be a strange product.

It also **improves the perimeter position**. Researching something a user already
owns is materially safer than surfacing candidates to buy: the ideas feed is cut
precisely because it pushes securities at a person, while a verdict on a holding
they came in with does not. The search box is the part to reconsider — scoped to
holdings and watchlist, this stays clean; opened to the whole universe, it drifts
back toward the thing we just removed.

| What | Disposition |
|---|---|
| `lead_analyst.py`, `analyst_tools.py` | Keep whole. No changes to the engine. |
| `symbol/` frontend (37,545 LOC) | Keep the research view; cut the surrounding surfaces that served browsing and idea-generation. Still the largest cut in the codebase, but far from all of it. |
| Entry point | From a holding in the plan. Not a top-level tab, not a global search box. |
| Verdict framing | Unchanged — a valuation assessment, identical for anyone asking about that ticker. |

### 3c. Keep unchanged

Portfolio ingestion (CSV, SnapTrade), `portfolio_*` engines, `tax_engine`,
conviction capture, auth, billing, email, the compliance perimeter, the review
register, the workbench, the research library.

### 3d. Cut from the perimeter list, not the codebase

The four components previously classed as advice — new-money allocator,
allocation targets, portfolio constructor, action-plan panel — are **removed from
the product** rather than reframed. Their function is absorbed by step five,
where the user authors the target and the system computes consequences. That is
the whole design, and keeping a parallel path that proposes a portfolio would
undo it.

---

## 4. What gets built

### Phase A — The spine — **BUILT**

**A1. The plan object.** Migration for `transition_plan`: user, current snapshot,
chosen target allocation, stage, created/updated. Everything else reads from it.
Without this the product is tools again.

**A2. Position view.** Reuse `portfolio_*` and the existing concentration
analysis. Add asset-class and currency rollup from the diagnostic work. One
screen: what you hold, how concentrated, in what currencies, at what cost.

**A3. Strip the shell.** Remove the tab navigation and the right-hand actions
panel. Replace with the single staged flow. This is mostly deletion.

### Phase B — The evidence — **BUILT (B-full, not B-lite)**

The decision was to go straight to B-full and ingest rather than ship a fixed
ladder. That turned out to be far cheaper than this plan feared, because the
data was already on disk and had simply never been landed.

**B0. The century history — done.** `jst-d4-normalized.csv`, already present in
the fund source-data directory, carries the Jordà-Schularick-Taylor R6 series:
equity, long government bond and bill returns plus a CPI index, 18 countries,
1870–2020. Ingested to `asset_return_annual`: **9,557 observations**, nominal
and real side by side. The three corridors are all well covered — USA 149
complete years, GBR 150, NLD 121.

Four things are computed at ingestion rather than left to callers, because
getting any of them wrong downstream would be invisible:

| Decision | Why it is a refusal, not a nicety |
|---|---|
| Inflation derived from the CPI **level**, chain broken across gaps | A spanned three-year hole reads as one enormous inflation year and poisons every real return built on it |
| Real returns paired with their own country and year | Nothing downstream can deflate a Dutch return with American inflation |
| Bills recorded as a **rate**, not a total return | Defensible as the return of a rolled portfolio; the difference is written into the series definition rather than assumed |
| Zero parsed rows is a **failure** | `ok:True, rows_written:0` has cost this codebase before |

**Not in this source, and named so:** gold, real estate, corporate credit. The
absence is reported by the ingest rather than discovered by a caller.

**B1. The ladder — done, and now computed rather than fixed.** Eight reference
mixes from all-equity to 30/50/20, each evaluated over the full span with
rolling 5/10/20/30-year windows and the share of windows that ended below where
they started. Because it is computed, the country and the real/nominal basis are
both live controls rather than baked into an artifact.

**B3. Side-by-side comparison — done.** Up to eight mixes over one common
period, returned in the order supplied, carrying no score and no concept of a
winner. Tested as a property.

**What the evidence immediately surfaced.** Over US real returns 1872–2020,
all-equity's *worst* twenty-year window (+0.9%/yr) is better than 60/40's
(−0.2%/yr). Bonds hurt in the inflationary stretches. That is counterintuitive,
true, and precisely the kind of thing a rule of thumb cannot give you — which is
the argument for showing the record instead of a rule.

**B2. Regime stress — still open.** The corpus stresses regimes, not named
episodes, and users will ask for 2008 and the 1970s. With annual history now
queryable, mapping regimes to dated episodes is straightforward; it is not built.

### Phase C — The path — **BUILT** — *the moat*

**C1. Make `compute_rebalance_plan` tax-aware.** Verified: it currently contains
no lot, gain or tax logic, and `tax_engine` sits beside it unused for this. Join
them — given current lots and a user-chosen target, produce a staged path with
realised gains and holding-period consequences per step.

**C2. Staging.** The same move over one year versus three. Which lots cross into
long-term treatment and when. What losses elsewhere can absorb.

**C3. Cross-border layer.** PFIC ordering, UK non-reporting fund treatment, Box 3
consequences — applied *inside* the path rather than as a separate product. This
is where the NRI work lands.

**C4. Professional review.** A transition plan that miscounts holding periods or
misses a wash sale is worse than none. Same treatment the PFIC engine got:
reviewed before anyone acts on it.

### Phase D — Coherence — **BUILT FOR THE LIVE WEDGE; DEEP CLEANUP REMAINS**

**D1. Re-scope the copilot** to the plan and the evidence. Delete tools that
served the cut surfaces. Live-product entry points are now scoped to holdings,
policy, tax-cost, evidence, and revisit work; deeper backend/tool removal remains
a cleanup item rather than an activation blocker.

**D2. Conviction capture on the target.** The user authors why they chose this
allocation. Already built; point it at the plan instead of at single stocks.

**D3. Revisit triggers.** Drift bands, vest dates, regime changes. The vest
calendar is this product's real clock. A first live loop now exists for saved
manual triggers; automated broker/engine-trigger firing remains later work.

---

## 5. Perimeter rules for the new product

Non-negotiable, and the reason the product is viable at all.

1. **Never rank allocations.** Show consequences side by side; never mark one best.
2. **Never propose a target.** No defaults, no "suggested for you", no optimiser.
3. **The user authors the target**, and the system computes the path to it.
4. **Compare paths, never rank them.** Step C is where this is hardest.
5. Every client-facing payload passes `assert_no_recommendation`.

If a future change breaks rule 1 or 2, the product becomes regulated investment
advice. That is not a stylistic preference — it is the difference between
shipping and needing a licence.

---

## 6. Sequencing and gates

```
Week  1-3   A  spine: plan object, position view, strip the shell
            (start the data licence conversation NOW — it gates B)
Week  3-6   B  evidence: B-lite ladder + regime stress + workbench (modern)
            B0 ingestion runs in parallel; B-full follows when it lands
Week  6-10  C  the path: tax-aware transition               ← the moat
Week 10-12  D  coherence: copilot, conviction, triggers
```

**C does not depend on B.** With the licence assumed, B-lite is unblocked and can
run in sequence — but B-full waits on data acquisition, and C should not wait for
it. If B0 slips, build the moat and ship the fixed ladder; the product is still
coherent.

---

## 6b. Where this actually got to

Executed 2026-08-24. Six commits on `claude/transition-product`.
Updated 2026-09-23 from the live `main` baseline.

| | Status | Evidence |
|---|---|---|
| **B0** century ingestion | Built | 9,557 rows, 18 countries, 1870–2020 |
| **B1/B3** ladder + comparison | Built | Computed live; country and basis are controls |
| **B2** regime -> episode mapping | Built v1 | Macro header now maps the current regime to named historical periods to inspect, explicitly framed as analogues rather than forecasts |
| **A1** plan object | Built | `transition_plan`, frozen snapshot, no default target |
| **A2** position view | Built | Holdings, concentration band, currency exposure |
| **A3** the shell | Built | `/plan`, six stages, one object |
| **C1-C3** tax-aware path | Built v2 | Depleting lot pool, staged routes, US wash-sale/UK 30-day guard, UK Section 104 pooling, assumed trading costs, and tax-currency conversion for mapped lots |
| **C4** professional review | Open | Rule shapes were checked against public IRS/HMRC guidance; no qualified tax professional has signed off |
| **D1** copilot re-scope | Built for visible product; cleanup remains | Command palette, empty states, suggestion chips, workflow labels and `/screen` fallback now point to holdings, policy, cost, evidence and revisit work. Product gate `copilot_entry_points_scoped_to_holdings` prevents the old stock-discovery prompts returning. The visible macro deploy CTA and chat deploy affordance are now isolated back to Plan; underlying legacy engines can still be removed later. |
| **D2** conviction capture | Built | Required rationale on the target, shown back at tracking |
| **D3** revisit triggers | Built v1; automation remains | Saved manual triggers classify as due/upcoming/watching, surface in Portfolio as "What Dawo is watching for you," and appear in Plan Tracking. Product gate `revisit_triggers_fire_in_product` guards this. Full broker/event notification automation is not yet built. |
| **The cut** | Built | 6,854 lines removed, production build green |

Current focused verification: tax-cost map UI, regime episodes, hash routing,
transition cost map, and transition plan tests are green.

### Four bugs the build found that reading would not have

1. **Staged routes realised less total gain than selling at once.** The lot pool
   tracked only full consumption, so a part-sold lot returned at full size the
   next year and staged routes kept re-selling the cheapest lots. Staging moves
   *when* gain lands, never how much. The error flattered the product, which is
   the direction that matters.
2. **Every individual stock came back unclassified.** `asset_class` is only ever
   populated for pooled vehicles, so the fail-closed gate rejected every
   portfolio of single names — most of the portfolios this exists for. A share
   in one company is equity by definition; a fund that has not said what it
   holds is the genuinely unknown case.
3. **Informative refusals rendered as raw JSON.** The client flattened error
   bodies to strings, so actionable guidance reached the screen as a 409 blob.
4. **The path stage was unreachable with a target saved.** The rail allowed the
   furthest stage visited but not the next one.
5. **The standalone tax-cost map could pass recent purchases in the wrong
   shape.** The route path used the grouped mapping the wash-sale guard expects;
   one map path could fall through with an empty list and crash only for US/UK
   loss-sale rows. This is now covered.

### What is genuinely not done

- **C4, the professional review.** The path computes holding periods, lot
  ordering, staged gains, US/UK 30-day loss-sale constraints, UK pooled cost,
  assumed trading costs, and mapped lot currency conversion. Nobody qualified
  has checked it, and a transition plan that miscounts a holding period or tax
  rule is worse than none. This gates external reliance, not internal beta use.
- **Jurisdiction depth beyond the modeled cases.** US and UK rule shapes are
  covered for the core transition problem. Other residences, account-specific
  rules, spouse/IRA/dividend reinvestment edge cases, and user-specific tax
  facts remain outside the current computation.
- **Automated trigger engine.** Saved manual revisit triggers now fire in the
  live UI, but broker-driven vest calendars, engine-driven regime changes and
  notification delivery are not yet automated.
- **Copilot deep cleanup.** Visible assistant entry points are scoped to the new
  product and guarded by the release gate. Legacy deploy entry points are now
  isolated from normal routing; lower-level old discovery engines still exist
  for compatibility and should be removed in a separate cleanup pass.

### Updated done / to do / not doing now

**Done now, live on `main`**

- Main repo/live baseline verified and deployed from `main`.
- Landing hero and product contract centered on "The decision system for your
  biggest investments."
- Manual big-position activation check shipped in-app and on landing.
- Saved manual revisit triggers classify as due/upcoming/watching.
- Portfolio now surfaces saved triggers as a live “What Dawo is watching for
  you” loop.
- Plan Tracking now shows saved quick-check triggers as active watch items.
- Visible copilot entry points are scoped away from stock discovery and toward
  holdings, policy, tax-cost, evidence, and revisit work.
- Visible macro/new-capital deploy entry points are isolated back to Plan so
  the product does not invite a stock-picking or portfolio-construction flow.
- Research surface copy now frames broader names as research candidates to
  examine, not ranked opportunities or recommendations.
- Tax-aware path now models US/UK 30-day loss-sale constraints, UK Section 104
  pooling, assumed trading costs, tax-currency conversion for mapped lots, and
  a row-level warning in the standalone tax-cost map.
- Macro regime view now maps each regime to named historical periods to inspect,
  with "analogues, not forecasts" in the UI.
- Product release gate passes with guards for manual activation, revisit-loop
  firing, and copilot scope.

**To do next, excluding pricing**

- Professional tax/path review before external users rely on transition routes.
- Build automated revisit firing from broker events, vest calendars, regime
  changes and driver prints, with notification delivery.
- Add account-specific and household-level tax edge cases after professional
  review names the priority order.
- Remove lower-level legacy discovery/deploy engines once no retained surface
  depends on their data.
- Add user-adjustable trading-cost assumptions after observing whether the
  current stated default creates confusion.

**Not doing now**

- Pricing changes.
- New-stock recommendation or portfolio-construction flows.
- Execution, broker orders, or trade routing.
- A full rewrite of the Research candidate infrastructure before observing
  whether the current scoping removes user confusion.

## 7. Kill criteria, pre-registered

1. **No usable asset-return series** — whether for cost, licence terms or
   coverage — → the product ships with a fixed ladder and modern-era
   backtesting only. Survivable, materially weaker, and the decision should be
   taken deliberately rather than by default.
2. **Fewer than 4 of 10 users** in discovery describe the transition — not the
   destination — as the hard part → the moat is not where we think it is.
3. **Phase C review fails** → the path cannot ship, and what remains is a
   backtester with free competitors.

---

## 8. What stays behind on `main`

dawo.ai continues to run, unchanged, on `main`. Nothing in this plan touches it.
If this fork fails, the fallback is not a rebuild — it is the product that is
already live.

---

*Build statuses verified by inspection on 2026-08-24. Cut decisions are
judgement, offered so they can be argued with; the measurements are not.*
