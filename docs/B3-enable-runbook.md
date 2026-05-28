# B3 Enable Runbook — Fly production flag flips

**Date:** 2026-05-28
**Scope:** B3.a (guidance_consistency) + B3.b (energy_macro) production activation

Both engines ship default-OFF. Local dev + test runs flag-on without
needing Fly changes. To enable in production, follow the steps below.

---

## B3.a — Guidance Consistency Engine

**Cost:** $0/month recurring (zero LLM, zero external API)
**Prereq data:** earnings_transcript_signals (≥4 quarters per symbol for non-INSUFFICIENT band) + earnings_actuals (current refresh job already populates this)

### Step 1 — Backfill transcripts to 8Q depth (if not already done)

The consistency engine needs ≥4 quarters of transcript history per
symbol to assign HIGH / MEDIUM / LOW bands. Symbols with 1-3 quarters
land at INSUFFICIENT and produce no signal.

```bash
cd services/api
# Verify env (especially ANTHROPIC_API_KEY which may be empty in some shells)
export ANTHROPIC_API_KEY="$(grep '^ANTHROPIC_API_KEY=' ../.env | cut -d= -f2-)"
export API_NINJAS_API_KEY="$(grep '^API_NINJAS_API_KEY=' ../.env | cut -d= -f2-)"

# Dry-run first to confirm scope + cost
PYTHONPATH=. TRANSCRIPTS_ENABLED=1 .venv/bin/python -m scripts.backfill_transcripts \
  --eligible-only --n-quarters 8 --dry-run

# Then the real run (~$0.002 / quarter, see dry-run output for totals)
PYTHONPATH=. TRANSCRIPTS_ENABLED=1 .venv/bin/python -m scripts.backfill_transcripts \
  --eligible-only --n-quarters 8
```

For deeper history (recommended once 8Q proven):
```bash
PYTHONPATH=. TRANSCRIPTS_ENABLED=1 .venv/bin/python -m scripts.backfill_transcripts \
  --eligible-only --n-quarters 12
```

### Step 2 — Local smoke test against backfilled data

```bash
PYTHONPATH=. GUIDANCE_CONSISTENCY_ENABLED=1 \
  .venv/bin/python -m scripts.smoke_guidance_consistency
```

Reports band distribution + top credible / chronic over-promiser /
sandbagger lists. Confirm the output looks reasonable before flipping
on Fly.

### Step 3 — Enable on Fly

```bash
flyctl secrets set GUIDANCE_CONSISTENCY_ENABLED=1 \
  --app api-morning-silence-6501
```

The weekly cron `job_guidance_consistency_refresh` then fires Sunday
04:15 UTC. The first Sunday run populates rows for every symbol with
transcript history; the Lead Analyst briefing block (`### GUIDANCE
CONSISTENCY`) starts surfacing in subsequent analyses.

### Verification

```sql
SELECT band, COUNT(*) AS n,
       AVG(credibility_score) AS avg_score,
       AVG(n_quarters_analyzed) AS avg_qtrs
FROM guidance_consistency
GROUP BY band
ORDER BY n DESC;
```

Expected post-backfill: ≥30 symbols with non-INSUFFICIENT bands,
~3-5 chronic over-promisers, ~2-4 sandbaggers.

### Rollback

```bash
flyctl secrets unset GUIDANCE_CONSISTENCY_ENABLED \
  --app api-morning-silence-6501
```

The briefing block + cron silently no-op when the flag is off.
Persisted rows remain in `guidance_consistency` table (no cleanup
needed).

---

## B3.b — Energy Macro Engine

**Cost:** $0/month recurring (free FRED + EIA tiers, free Baker Hughes scrape)
**Prereq data:** none (engine writes its own rows)

### Step 1 — Sign up for free API keys

Required for the v2 FRED path to light up:

1. **FRED** (5 min): https://fred.stlouisfed.org/docs/api/api_key.html
   - Covers EIA petroleum mirror (4 weekly series) + drilling proxy index
2. **EIA direct** (5 min, *optional*): https://www.eia.gov/opendata/register.php
   - Only needed if you want EIA data outside FRED's weekly cadence
   - The engine tries EIA first, falls back to FRED if EIA_API_KEY is missing

### Step 2 — Set keys on Fly

```bash
flyctl secrets set \
  FRED_API_KEY=<your-key> \
  --app api-morning-silence-6501

# Optional:
flyctl secrets set \
  EIA_API_KEY=<your-key> \
  --app api-morning-silence-6501
```

### Step 3 — Enable + trigger initial fill

```bash
flyctl secrets set ENERGY_MACRO_ENGINE_ENABLED=1 \
  --app api-morning-silence-6501

# Optional one-shot to populate the first row immediately (otherwise
# wait for Sat 03:30 UTC cron):
flyctl ssh console --app api-morning-silence-6501 -C \
  'cd /app && PYTHONPATH=. python -c "from app.engines.energy_macro_engine import run_energy_macro_refresh; print(run_energy_macro_refresh())"'
```

### Verification

```sql
SELECT region, as_of, rig_count_na, rig_count_na_delta,
       jsonb_object_keys(eia_series),
       opec_release->>'kind',
       summary, run_ts
FROM energy_macro_signals
ORDER BY run_ts DESC
LIMIT 5;
```

Expected: at least one row populated within 1 minute of the trigger
command. Sources column should include at least one of
`baker_hughes` / `eia` / `opec` (often a partial subset — graceful
degradation when one source fails).

Energy-sector LA analyses (XOM / CVX / COP / EOG / SLB / etc.) should
start showing `### ENERGY MARKET CONDITIONS` in their briefing within
the next analysis cycle.

### Rollback

```bash
flyctl secrets unset ENERGY_MACRO_ENGINE_ENABLED \
  --app api-morning-silence-6501
```

Same no-op semantics as B3.a.

### Known live-feed issues (v1 → v2 migration)

These were caught during 2026-05-28 live verification:

- **Baker Hughes direct scrape** times out (anti-bot wall). v2 fallback
  to FRED drilling proxy index works when FRED_API_KEY is set.
- **OPEC RSS / press-room** returns 403 Cloudflare. No clean fallback;
  the `opec_release` column stays NULL until OPEC content is recoverable
  via the news pipeline (`news_classifier` already classifies OPEC
  decisions as regulatory_action events when NEWS_INGESTION_ENABLED).
- **EIA direct** works when EIA_API_KEY is set, redundant with FRED.

If after enable you see `summary` column NULL or only OPEC-blank rows,
the engine is healthy but every source returned None — check
`FRED_API_KEY` is set and recent observations exist on
`fred.stlouisfed.org/series/WCESTUS1`.

---

## Combined enable in one shot

If you want to flip both at once after backfill:

```bash
flyctl secrets set \
  GUIDANCE_CONSISTENCY_ENABLED=1 \
  ENERGY_MACRO_ENGINE_ENABLED=1 \
  FRED_API_KEY=<key> \
  --app api-morning-silence-6501
```
