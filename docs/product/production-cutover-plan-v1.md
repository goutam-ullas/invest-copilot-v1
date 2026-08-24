# Bringing main to this version — production cutover plan

**Date:** 2026-08-24
**Branch:** `claude/transition-product` → `main`
**Targets:** Fly `api-morning-silence-6501` · Vercel (dawo.ai) · Neon Postgres

---

## 0. This reverses an earlier decision, deliberately

`transition-product-build-plan-v1.md` said this branch would run as a
separate product — its own Fly app, Vercel project and database — and
**never merge back**. That was the right call while the thesis was
unproven. Bringing it to `main` instead means dawo.ai *becomes* this
product, and the fallback stops being "the thing already live" and starts
being "the previous commit". That is a real reduction in safety and it
should be a decision rather than a drift.

What makes it defensible now:

- **Every schema change is additive.** All nine pending migrations were
  checked statement by statement: zero `DROP TABLE`, `DROP COLUMN`,
  `DELETE FROM` or `TRUNCATE`. Nothing existing is altered.
- **`main` has not moved** since the fork — 75 commits ahead, 0 behind. A
  fast-forward, no rebase, no merge conflicts.
- **The removed surfaces are narrow.** Board, book, investigations,
  markets, track-along. Ideas, Today, Portfolio, Positions, themes,
  sectors and the Lead Analyst path are all intact.

---

## 1. What actually ships

| | |
|---|---|
| Commits | 75 |
| Migrations | 9 (`20260806_0250` → `20260824_0258`), all additive |
| New API routes | ~30 under `/transition/*` |
| New copilot tools | 13 |
| Tests | 440 across the transition suite |
| New user surface | Transition tab (strategy lab → policy → path → tracking) |
| Removed | Track-Along, board, book, investigations, markets |

---

## 2. Data that has to exist in production

Three ingestions feed the lab, and **none of their source files are in
git** — they are licensed research data under
`services/api/.fund-account-truth/`, which is gitignored.

| Ingest | Source | Size | Produces |
|---|---|---|---|
| `ingest_century_returns.py` | JST CSV + AQR xlsx + World Bank xlsx | 1.4 MB | ~9,900 annual rows |
| ` └ regional blends` | derived from the above | — | 300 rows |
| `ingest_lab_series.py` | 13 instrument CSVs | 3.4 MB | 1,108 monthly rows |

**Total source: 7.1 MB. Total output: under 12,000 rows.**

That ratio decides the approach. **Do not ship the licensed files to Fly.**
Run both ingests once from a machine that already holds them, pointed at
the production database:

```
NEON_CONN_STR="<prod>" PYTHONPATH=. python scripts/ingest_century_returns.py
NEON_CONN_STR="<prod>" PYTHONPATH=. python scripts/ingest_lab_series.py
```

Both are idempotent — they upsert on their unique indexes, so a re-run
corrects rather than duplicates.

> This departs from the house pattern of piping scripts over `fly ssh`
> rather than extracting the connection string. The pattern exists so
> credentials stay on Fly, and it is the right default. Here the
> alternative is putting licensed third-party data on an application
> server permanently to save one connection, which is the worse trade. If
> that is unacceptable, the fallback is to copy the 7.1 MB to Fly, run the
> ingests there, and delete the files in the same session.

**Verify after ingest** — the lab returns empty rather than failing when
these tables are absent, which is the exact `ok:True, rows_written:0`
shape that has cost this codebase before:

```sql
SELECT asset_class, COUNT(*), MIN(year), MAX(year)
  FROM asset_return_annual GROUP BY asset_class;      -- 6 classes, 1870→2024
SELECT COUNT(*), MIN(month), MAX(month)
  FROM lab_asset_return_monthly;                      -- 1108, 2016-09→2026-08
SELECT COUNT(*) FROM lab_asset;                       -- 11
```

---

## 3. Local hacks — inventory and production equivalent

Every one of these was a local-only override. The audit below is the point
of this section: each is either environment-scoped (harmless) or needs a
production decision.

| Hack | Where | Production |
|---|---|---|
| `NEON_CONN_STR=sqlite:///tmp/plan-dev.db` | shell only | Real Neon string, already set |
| `SUPABASE_JWT_SECRET=local-dev-only-secret` | shell only | Already a Fly secret. **Never ship the local value** |
| `CORS_ALLOW_ORIGINS=localhost:3100` | shell only | Unset in prod; existing config governs |
| `BACKEND_URL` / `NEXT_PUBLIC_STREAM_URL` → localhost | `apps/web/.env.local` | Gitignored, never deployed. Confirmed |
| CSP allowing `localhost:8080` | `next.config.js` | Guarded by `process.env.NODE_ENV === "development"`. Production string is byte-identical to before |
| Hand-created `analyst_rankings` in SQLite | local db only | Exists natively on Postgres. The demo-seeder write is correct there and was **never verifiable locally** |
| `.claude/launch.json` `transition-web` entry | committed | Developer tooling, not shipped. Points at the worktree path — **remove before merge** |

Three genuinely new environment variables, all optional with sensible
defaults, all only read by the ingestion scripts:
`CENTURY_JST_CSV`, `LAB_MARKET_DATA_DIR`, `FUND_DOCS_ROOT`.

`openpyxl>=3.1.0` is already in `requirements.txt`. No new dependency.

---

## 4. What is not production-ready, and gates on it

**C4 — the professional review of the transition path.** Unchanged and
still the real gate. The path computes holding periods, lot ordering and
staged gains, and nobody qualified has checked it. A transition plan that
miscounts a holding period or misses a wash sale is worse than none.

**Ship the tab behind a flag until C4 clears.** The lab, the frontier, the
policy statement and the forward surfaces are all research and carry no
tax arithmetic. Stage three — the path — is the one that does. Gate that
stage, not the tab.

Also still open, and none of it blocks a merge:

- Wash sales are detectable (`tax_engine.detect_wash_sales`) and not detected.
- UK Section 104 pooling is flagged in the path output and not applied, so a
  UK route is indicative rather than computed.
- Every lab figure is gross of tax and of cost beyond what is inside the funds.
- Multi-currency portfolios are flagged, not converted.
- `analyst_rankings` demo seeding is unverified — SQLite has no such table, so
  it was only ever exercised through a hand-built schema. **It runs for the
  first time in production.**

---

## 5. Sequence

**Before merging**

1. Remove the `transition-web` entry from `.claude/launch.json`.
2. `git checkout main && git pull` — confirm still 0 behind.
3. Run the full backend suite on **Postgres**, not SQLite. Memory of this
   codebase: SQLite tests hide Postgres bugs, and `ok:True` with
   `rows_written:0` is the shape they hide.
4. `npm run build` in `apps/web` — expect 102 pages, zero type errors.
5. Check `analyst_run_progress` for in-flight analyst runs before touching Fly.

**Merge and migrate**

6. `git push origin main` first — that push *is* the rollback point.
7. Merge the branch fast-forward.
8. `fly deploy --remote-only --wait-timeout 600`. The release command runs
   the nine migrations. Additive, so a partial apply leaves the existing
   product working.
9. Confirm the head: `SELECT MAX(revision) FROM schema_migrations;` → `20260824_0258`.

**Ingest**

10. Run both ingestion scripts against production.
11. Run the three verification queries in §2. **An empty table here means
    the lab renders a blank tab, not an error** — so this check is the
    difference between shipping the feature and shipping its shell.

**Web**

12. Vercel deploys from `main` automatically. If the GitHub Action is still
    billing-blocked, `vercel --prod` from the repo root.
13. Smoke the five rail items, then the four transition stages.

**After**

14. Flip the C4 gate on stage three only when the review clears.
15. `fly deploy` skips standalone scheduled machines — if the scheduler
    machine needs the new code, deploy it explicitly.

---

## 6. Rollback

Three independent levers, in increasing order of cost:

- **Web only** — redeploy the previous Vercel build. The API keeps serving;
  the new tables sit unread. This covers most of what could go wrong,
  because most of the change is frontend.
- **API** — `fly deploy` the previous image. The nine migrations stay
  applied and unread, which is safe precisely because they are additive.
- **Schema** — nothing to roll back. No existing table was altered.

The one thing with no clean rollback is **user data written to the new
tables** — plans, saved mixes, policy statements. Reverting the code
orphans them rather than losing them, and re-deploying picks them back up.

---

## 7. The honest summary

The merge is low-risk: additive schema, clean fast-forward, narrow
removals, and rollback that mostly means redeploying a frontend.

The two real risks are not in the merge:

1. **The ingestion is a separate manual step**, and if it is skipped the
   Transition tab renders empty without erroring. That is the failure most
   likely to happen and least likely to announce itself.
2. **The tax path has not been reviewed.** It should stay gated until it
   has been, and everything else can ship today.
