# Ops Guide

Operations reference for running Dawo in production.

---

## 1. Infrastructure Topology

| Component | Host | Details |
|---|---|---|
| API (FastAPI) | Fly.io `api-morning-silence-6501` | Process group `app`, 2 instances |
| Worker (durable jobs) | Fly.io | Process group `worker`, 2 instances |
| Scheduler (cron) | Fly.io | Process group `scheduler`, 1 instance |
| Database | Neon Postgres | `NEON_CONN_STR` secret |
| Object Store | S3-compatible | SEC filing artifacts |
| Frontend | Vercel | `apps/web` |

Config: `services/api/fly.toml`. Migrations run via Fly `release_command` on every deploy.

---

## 2. Auth Model

- All `/engines/*` routes require `X-API-Key: $SERVICE_API_KEY` when `ENABLE_AUTH=true`.
- User-scoped routes require a valid Supabase bearer token (`Authorization: Bearer ...`) when `REQUIRE_USER_LOGIN=true`.
- Frontend proxies requests with the service key from its environment.

---

## 3. Required Secrets

### Fly (`services/api`)
```
NEON_CONN_STR
SERVICE_API_KEY
ENABLE_AUTH=true
REQUIRE_USER_LOGIN=true
SUPABASE_URL
SUPABASE_JWT_SECRET
SUPABASE_JWT_AUD=authenticated
ANTHROPIC_API_KEY       # Primary LLM (Lead Analyst, advisor, thesis)
OPENAI_API_KEY          # Fallback LLM only
FINNHUB_API_KEY
POLYGON_API_KEY
SEC_USER_AGENT          # Required for SEC EDGAR (your name/email)
SLACK_WEBHOOK_URL       # Alerts
LEAD_ANALYST_ENABLED=1             # Enable Lead Analyst agentic pipeline (primary path)
LEAD_ANALYST_MODEL                 # Default: claude-sonnet-4-20250514
ANALYST_ADVERSARIAL_DEBATE=1       # Legacy debate kept behind flag as cold fallback (retirement target 2026-05-13)
ANALYST_MODEL                      # Default: claude-sonnet-4-20250514
ADVISOR_MODEL                      # Default: claude-sonnet-4-20250514
EVENT_MONITOR_ENABLED=1            # 15-min intraday price polling + EDGAR watch
EVAL_SKIP_CONSENSUS=true           # Set true when Finnhub premium not available
```

### Vercel (`apps/web`)
```
NEXT_PUBLIC_API_URL
SERVICE_API_KEY
NEXT_PUBLIC_SUPABASE_URL
NEXT_PUBLIC_SUPABASE_ANON_KEY
```

### GitHub Actions (CI/CD)
```
FLY_API_TOKEN
NEON_CONN_STR, OPENAI_API_KEY, SERVICE_API_KEY
SUPABASE_URL, SUPABASE_JWT_SECRET
VERCEL_TOKEN, VERCEL_ORG_ID, VERCEL_PROJECT_ID
```

---

## 4. Local Development

```bash
# Backend
cd services/api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. python scripts/migrate.py
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Tests (126 test files)
./scripts/test_local.sh                          # full suite
./scripts/test_local.sh tests/test_X.py -v       # single file

# Frontend
cd apps/web && npm ci && npm run dev
```

---

## 5. Deployment

### API (Fly)
```bash
cd services/api
fly deploy --config fly.toml          # deploys + runs migrations
fly secrets set KEY=value             # update secrets (triggers rolling restart)
```

**Manual rollback:**
```bash
fly releases --app api-morning-silence-6501
fly releases rollback <version> --app api-morning-silence-6501
```

### Web (Vercel)
Push `apps/web` changes to `main`. GitHub Actions (`.github/workflows/deploy-web-vercel.yml`) builds and deploys automatically.

### Post-Deploy Verification
```bash
API="https://api-morning-silence-6501.fly.dev"
KEY="$SERVICE_API_KEY"

curl "$API/health"
curl "$API/engines/ops/summary" -H "X-API-Key: $KEY"
curl "$API/engines/ops/eval/holistic?quick=true" -H "X-API-Key: $KEY"
```

---

## 6. Scheduler Jobs

Key jobs in `app/workers/scheduler.py`:

| Job | Schedule | Notes |
|---|---|---|
| `shared_data.refresh` | Daily | Screener + docloader + market data sync |
| `insider.refresh` | Daily 07:00 UTC | SEC Form 4 for coverage symbols |
| `consensus.refresh` | Daily 06:00 UTC | Finnhub EPS estimates (premium tier); also writes to `earnings_actuals` (1,440+ rows / 182 symbols of beat/miss history) |
| `analyst.run` | Daily | `run_analyst_latest(top_n=50, process_limit=50)` → Lead Analyst agentic loop (13 tools, 6-step scorecard, 6-dim including optionality) for all eligible symbols. Pre-LA: assumptions_researcher reads risks/opportunities/transcripts/segments/4-quarter `guidance_trajectory`/consensus revision momentum. Tool diagnostics (`sensitivity_analysis`, `stress_summary`, `reverse_dcf`) persist into `analyst_research.thesis_json.checklist`. |
| `earnings.calendar` | Daily 07:00 UTC | Upcoming earnings dates. Phase 6.0a fix (commit `5c7225bc`): Finnhub `/calendar/earnings` now passes `from=today, to=today+90d` — without these params the endpoint returns empty (root cause of the 2026-04-18 stale-calendar incident). |
| `earnings.preview` | Daily 08:00 UTC | Pre-earnings previews |
| `transcripts.refresh` | Daily 14:45 UTC | API Ninjas (Developer tier) → Haiku extraction → `earnings_transcript_signals`. Idempotent on `(symbol, quarter_label)`. Phase 6.1f added 4-quarter backfill via `scripts/backfill_transcripts.py`. |
| `risk_factors.refresh` | Sunday 03:30 UTC | Item 1A → Haiku → `filing_risk_factors` (6 categories + EV-framework metadata) |
| `opportunities.refresh` | Sunday 03:40 UTC | Item 7 MD&A + Item 1 Business → Haiku → `filing_opportunities` (5 categories + `disruption_winner`) |
| `segments.refresh` | Sunday 03:50 UTC | **Phase 6.1a** — FMP `/stable/revenue-product-segmentation` + `-geographic-segmentation` → `company_segments`. Free tier; covers ~94% of universe. Drives `segment_model` auto_seed and 6.1d segment-aware stress. |
| `assumption.refresh` | Sunday 04:00 UTC | Pre-warm `assumption_research_cache` (Haiku-calibrated DCF inputs) for next nightly LA run |
| `event.monitor` | Every 15 min | SEC EDGAR EFTS poll + price moves (reads `market_price_intraday`) |
| `market_price.intraday` | Every 15 min (market hours) | Polygon intraday snapshots → `market_price_intraday` |
| `event_driven_reanalysis` | Hourly (market hours) / 6h off-hours | Re-run Lead Analyst on symbols with material events, with 4-hour dedup guard |
| `etf_verdict.refresh` | Weekly | Haiku LLM verdicts for equity ETFs, rule-based for bond/cash/alt |
| `retention.cleanup` | Daily | Prune stale intraday prices and orphaned rows |
| `comps.refresh` | Sunday 05:00 UTC | Peer comps for coverage symbols |
| `forward_model.refresh` | Sunday 06:00 UTC | Forward model for deep_covered symbols |
| `short_book.refresh` | Sunday 07:00 UTC | Short ideas generation |
| `attribution.run` | Sunday 08:00 UTC | Portfolio attribution |
| `eval.recommendation.backtest` | Daily | Shadow recommendation eval |
| `eval.calibration.run` | Daily | Shadow calibration eval |

**Manual backfill scripts** (idempotent, used after deploys or to seed a new feature):
- `scripts/backfill_item_1a.py` — Item 1A risk factors (Phase 2)
- `scripts/backfill_item_7.py` — Item 7 MD&A + Item 1 Business (Phase 2)
- `scripts/backfill_transcripts.py` — 4 historical quarters per symbol (Phase 6.1f, ~$0.59 one-time)
- One-off: `python -c "from app.engines.segment_engine import run_segments_refresh; print(run_segments_refresh(limit=150))"` to backfill segments outside the Sunday cron (Phase 6.1a)

---

## 7. Holistic Eval

The primary health metric. Score 0–100 across 5 dimensions with 5 launch gates (G1–G5).

```bash
# Quick mode (skips backtests — seconds)
curl "$API/engines/ops/eval/holistic?quick=true" -H "X-API-Key: $KEY"

# Full mode (runs all evals — minutes)
curl "$API/engines/ops/eval/holistic?quick=false" -H "X-API-Key: $KEY"
```

Current score: **74.6** (2026-03-01). Gates G1–G4 passing. G5 (scheduler stability) will clear once job timeout errors age out of the 24h window.

**Interpreting failures:**
- G2 (data freshness): Run insider + analyst engines for coverage symbols. Check `insider_signals` and `analyst_rankings` freshness.
- G5 (scheduler stability): Check `engine_run_state` for `timeout_guard_exceeded` errors. Deploy-orphaned failures (`orphaned_running_no_active_worker`) are filtered automatically.
- `eval_signal_population_rate` < 10: Analyst signals missing. Verify `OPENAI_API_KEY` and Finnhub/Polygon API keys are set.

---

## 8. Manual Engine Runs

Use these when a scheduled run fails or data is stale.

```bash
# Re-run analyst (targeted — only top 50 symbols, completes in ~60 min)
# IMPORTANT: always pass process_limit when calling from SSH; default is 2500 (takes hours)
fly ssh console --config fly.toml --machine <scheduler_id> --command "python3 -c \"
import sys; sys.path.insert(0, '/app')
from app.engines.analyst import run_analyst_latest
result = run_analyst_latest(top_n=50, process_limit=50, region='us')
print(result)
\""

# Re-run insider engine
curl -X POST "$API/engines/ops/insider/run" -H "X-API-Key: $KEY"

# Re-run screener
curl -X POST "$API/engines/ops/screener/run" -H "X-API-Key: $KEY"

# Trigger shared data refresh
curl -X POST "$API/engines/ops/shared-data/refresh" -H "X-API-Key: $KEY"
```

---

## 9. Operator Dashboards

| Endpoint | Purpose |
|---|---|
| `GET /engines/ops/summary` | Run state, job queue, health overview |
| `GET /engines/runs?limit=50` | Recent durable job history |
| `GET /engines/ops/eval/holistic?quick=true` | Holistic eval score + gate status |
| `GET /engines/ops/eval/recommendation/latest` | Recommendation eval (offline) |
| `GET /engines/ops/eval/calibration/latest` | Calibration eval (offline) |
| `GET /engines/analyst/quality-eval/latest` | Analyst quality eval |
| `GET /engines/ops/shared-data/refresh` | Data freshness status |

---

## 10. Common Incidents

### `401 Unauthorized` / invalid token
- Stale Supabase token in browser: user should sign out and sign back in.
- API ops calls: confirm `SERVICE_API_KEY` matches the Fly secret.

### G2 failing (data freshness < 90%)
- Run insider engine and analyst for coverage symbols.
- Check if `EVAL_SKIP_CONSENSUS=true` is set (required without Finnhub premium).

### G5 failing (scheduler failures)
- Check `/engines/runs?limit=50` for `timeout_guard_exceeded` errors.
- Deploy-orphaned errors (`orphaned_running_no_active_worker`) are automatically excluded from the gate.
- Genuine timeouts will age out of the 24h window naturally.

### Analyst rankings not updating
- The analyst writes `analyst_rankings` only at the **end** of the full run (not incrementally).
- If run is stuck, check the scheduler machine log and restart with `process_limit=50`.

### Stuck durable job
- `GET /engines/runs/{run_id}` to inspect.
- `POST /engines/ops/runs/{run_id}/retry` to retry.
- Orphaned running jobs are auto-reconciled on API startup.

### LLM calls failing
- Primary path uses `ANTHROPIC_API_KEY` + `claude-sonnet-4-20250514`. If Lead Analyst refuses to fire with "ANTHROPIC_API_KEY not set — agentic loop requires Claude", confirm the Fly secret is set and credits are available.
- OpenAI fallback requires `OPENAI_API_KEY` with quota.
- Legacy debate agent (under `ANALYST_ADVERSARIAL_DEBATE=1`) timeouts are expected and logged at WARNING level; they do not block the primary Lead Analyst run.

---

## 11. Health Checks

`services/api/scripts/check_scheduler_health.py` runs 12 DB-level checks and prints a summary. Run it after any scheduler-related deploy or when investigating pipeline freshness issues:

```bash
PYTHONPATH=. python -m scripts.check_scheduler_health
```

Key checks:

| Check | OK threshold | Warns when |
|---|---|---|
| `la_coverage` | ≥80% of eligible symbols have fresh (<7d) `lead_analyst:v1` rows | coverage falls below 80% |
| `legacy_analyst_rows` | 0 non-LA writes in last 24h | any non-`lead_analyst:v1` row appears |
| `intraday_price_age` | newest `market_price_intraday` row < 30 min during market hours | poller has stalled |
| `event_driven_reanalysis_lag` | symbols with material events re-analyzed within 4h | lag grows |
| `screener_freshness` | `screen_results` updated < 36h | daily job missed |

All 12 checks exit non-zero on WARN/FAIL so the script can be wired to an external monitor if desired.

---

## 12. Alerting

- Production validation alerts: `SLACK_WEBHOOK_URL`.
- Eval alerts: `EVAL_ALERTS_SLACK_WEBHOOK_URL` (fallback: `SLACK_WEBHOOK_URL`).
