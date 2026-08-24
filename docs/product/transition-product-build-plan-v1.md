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
| Lead Analyst + `analyst_tools` | ~25,100 LOC | **The hardest call.** Per-symbol DCF is irrelevant to an equity/bond split — but someone with 45% in one stock genuinely wants to know whether that stock is any good. Keep it, reachable *only* from a concentrated holding. Delete it from navigation. |
| `symbol/` frontend | 37,545 LOC | Reduce to a single slim view for a concentrated position. This is the largest single cut in the codebase. |
| Track-Along | ~1,350 LOC web | Evidence that the research is real. Moves into the library rather than being its own destination. |
| Copilot | ~14,200 LOC | Kept, but re-scoped: answers questions about *your position and the allocation evidence*, not "should I buy NVDA". Tool list shrinks with the cuts above. |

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

### Phase A — The spine (weeks 1–3)

**A1. The plan object.** Migration for `transition_plan`: user, current snapshot,
chosen target allocation, stage, created/updated. Everything else reads from it.
Without this the product is tools again.

**A2. Position view.** Reuse `portfolio_*` and the existing concentration
analysis. Add asset-class and currency rollup from the diagnostic work. One
screen: what you hold, how concentrated, in what currencies, at what cost.

**A3. Strip the shell.** Remove the tab navigation and the right-hand actions
panel. Replace with the single staged flow. This is mostly deletion.

### Phase B — The evidence (weeks 3–6)

**B1. Extract the ladder from `fund_policy`.** The frontier results — return,
volatility, maximum drawdown and recovery time per risk point — become a served
dataset rather than a research artifact. `fund_policy` stays as the provenance;
it does not get imported into the request path.

**B2. Regime stress.** The corpus stresses *regimes* (inflation, stagflation,
liquidity crisis, recession) and not *named episodes*. Users will ask for 2008,
2000, 2020 and the 1970s. Either map regimes to episodes with dates, or state
plainly that we show regimes — but do not let the UI imply episodes we do not
model.

**B3. Wire the workbench in.** It exists and is tested. It becomes step three of
the flow rather than a standalone tool at `/tools/workbench`.

> **Phase B is blocked on the century data licence.** JST, AQR and Ken French are
> non-commercial. Under this product definition that blocks the core, not a
> library page. Price a commercial replacement before starting B1.

### Phase C — The path (weeks 6–10) — *the moat*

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

### Phase D — Coherence (weeks 10–12)

**D1. Re-scope the copilot** to the plan and the evidence. Delete tools that
served the cut surfaces.

**D2. Conviction capture on the target.** The user authors why they chose this
allocation. Already built; point it at the plan instead of at single stocks.

**D3. Revisit triggers.** Drift bands, vest dates, regime changes. The vest
calendar is this product's real clock.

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
Week  3-6   B  evidence: ladder, regime stress, workbench   [GATED on licence]
Week  6-10  C  the path: tax-aware transition               ← the moat
Week 10-12  D  coherence: copilot, conviction, triggers
```

**C does not depend on B.** If the licence stalls, build the moat first and show
the evidence layer later. That ordering is worth taking deliberately rather than
discovering under pressure.

---

## 7. Kill criteria, pre-registered

1. **No compliant century dataset** under an agreed annual ceiling → Phase B ships
   without historical evidence, or the product is materially weaker. Decide the
   ceiling before quotes arrive.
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
