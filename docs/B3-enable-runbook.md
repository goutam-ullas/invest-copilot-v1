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

---

## B3.c Phase 0+1 — Body surfacing + trafilatura extraction

**Cost:** $0/month recurring (no API key, no subscription)
**Prereq:** none

### Step 1 — Deploy current code

```bash
cd services/api
fly deploy --remote-only --wait-timeout 600
```

Deploy pulls trafilatura into the worker image automatically via
`requirements.txt`. Adds ~150 MB to the worker image (acceptable).

### Step 2 — Enable extraction sweep

```bash
flyctl secrets set ARTICLE_EXTRACT_ENABLED=1 \
  --app api-morning-silence-6501
```

Phase 0 (body surfacing) requires no flag — it's a pure render-block
change that's live the moment the deploy completes.

Phase 1 (trafilatura extraction) starts populating `full_text` on the
next 04:30 UTC cron cycle. To populate immediately:

```bash
flyctl ssh console --app api-morning-silence-6501 -C \
  'cd /app && PYTHONPATH=. python -c "from app.engines.article_extractor_engine import run_article_extract_refresh; print(run_article_extract_refresh())"'
```

### Verification

```sql
SELECT
  COUNT(*) AS total_recent,
  COUNT(full_text) AS extracted,
  AVG(LENGTH(full_text)) FILTER (WHERE full_text IS NOT NULL) AS avg_extract_len
FROM news_articles_raw
WHERE fetched_at >= now() - interval '7 days';
```

Expected after one cycle: 100–300 rows with `full_text` populated, avg
length 1,500–4,000 chars. Per-publisher yield:

```sql
SELECT
  publisher_domain,
  COUNT(*) AS total,
  COUNT(full_text) AS with_full_text,
  ROUND(100.0 * COUNT(full_text)::numeric / COUNT(*), 1) AS yield_pct
FROM news_articles_raw
WHERE published_at::timestamp >= now() - interval '30 days'
  AND publisher_domain IS NOT NULL
GROUP BY publisher_domain
ORDER BY total DESC
LIMIT 15;
```

### Rollback

```bash
flyctl secrets unset ARTICLE_EXTRACT_ENABLED
```

`full_text` column stays harmless when null; no schema rollback.

---

## B3.c Phase 3a — Bloomberg + WSJ subscriber-cookie extraction

**Cost:** ~$54 year 1, then ~$74/mo (Bloomberg $35 + WSJ $39)
**Prereqs:** subscribe to Bloomberg + WSJ; export cookies from logged-in browser; ToS review

### Step 1 — Subscribe to publishers

| Publisher | Plan | Sign-up URL | Intro price |
|---|---|---|---|
| Bloomberg.com | Digital All Access | https://www.bloomberg.com/subscriptions | $1.99/mo for 3 months |
| WSJ | Digital Standard | https://store.wsj.com/shop/us/usnew/wsj-digital | $4/mo for 12 months |

Create accounts using a dedicated email so cookie-refresh reminders
don't get lost in the user's primary inbox.

### Step 2 — Export subscriber cookies

After logging in to each publisher in a fresh Chrome / Edge profile:

**Option A — Playwright codegen (recommended):**

```bash
# Install Playwright locally (one-time)
pip install playwright
playwright install chromium

# Launch headless = false, log in manually, save state
python -m playwright codegen \
  --save-storage=bloomberg-cookies.json \
  https://www.bloomberg.com/account/signin
# (log in interactively, then close the browser; storage state lands
# in bloomberg-cookies.json)

# Repeat for WSJ
python -m playwright codegen \
  --save-storage=wsj-cookies.json \
  https://accounts.wsj.com/login
```

**Option B — DevTools cookie export:**

1. Log in to bloomberg.com (or wsj.com)
2. Open DevTools → Application → Cookies → bloomberg.com
3. Export the full cookie list as JSON in this shape:
   ```json
   {"cookies": [{"name": "...", "value": "...", "domain": "...", "path": "/", "expires": ...}], "origins": []}
   ```

Store each file outside the repo (e.g. `~/dawo-secrets/`). Never commit.

### Step 3 — Install Playwright on the Fly worker image

Add to `fly.toml` (worker process group only, NOT api):

```toml
[build]
  # ... existing config ...

[processes]
  app = "uvicorn app.main:app --host 0.0.0.0 --port 8080"
  worker = "python -m app.workers.run_worker"

# Playwright Chromium for the worker process (B3.c Phase 3a)
# api process group skips this to keep cold-start fast.
[[mounts]]
  source = "playwright_browsers"
  destination = "/app/.cache/ms-playwright"
  initial_size = "1gb"
  processes = ["worker"]
```

Worker Dockerfile addendum (or fly.toml build step):

```bash
# After `pip install -r requirements.txt`:
playwright install chromium
```

Adds ~250 MB to worker image. Acceptable on Fly's worker process group.

### Step 4 — Set Fly secrets

```bash
# Read cookie file, set as single-line JSON
flyctl secrets set \
  BLOOMBERG_COOKIE_JSON="$(cat ~/dawo-secrets/bloomberg-cookies.json | jq -c .)" \
  WSJ_COOKIE_JSON="$(cat ~/dawo-secrets/wsj-cookies.json | jq -c .)" \
  BROWSER_EXTRACT_ENABLED=1 \
  --app api-morning-silence-6501
```

### Step 5 — Live verification

```bash
flyctl ssh console --app api-morning-silence-6501 -C \
  'cd /app && PYTHONPATH=. python -c "
from app.integrations.browser_extract import fetch
out = fetch(\"https://www.wsj.com/articles/<known-paid-article>\")
print(\"OK\" if out and len(out[\"full_text\"]) > 1000 else \"FAIL\")
print(out)
"'
```

Then trigger a sweep cycle:

```bash
flyctl ssh console --app api-morning-silence-6501 -C \
  'cd /app && PYTHONPATH=. python -c "from app.engines.article_extractor_engine import run_article_extract_refresh; print(run_article_extract_refresh())"'
```

Inspect the result dict — expect `extracted_browser` count > 0 if there
were paywalled URLs in the candidate set.

### Step 6 — Cookie refresh runbook (monthly)

Cookies expire after ~30 days. Set a calendar reminder to:

1. Re-run Step 2 to export fresh cookies
2. Re-run Step 4 to update the Fly secrets
3. Verify with a one-shot fetch via Step 5

If the sweep starts logging `paywall detected` in worker logs, cookies
have expired earlier than 30 days — refresh immediately.

### Caveats

- **ToS review.** Bloomberg.com Digital ToS allows personal use of
  paid content; WSJ + FT are stricter. For commercial-product use
  downstream of the LA briefing (e.g. user-facing pages that quote
  WSJ excerpts), get explicit legal review before flipping
  BROWSER_EXTRACT_ENABLED=1 in prod.
- **Cookie rotation.** Subscribers' sessions can be invalidated by
  publishers detecting unusual access patterns. Keep a backup cookie
  file from a different browser profile.
- **Worker compute.** Each browser fetch is ~2s wall time + ~200 MB
  RAM. Cap defaults to 100/run; raise carefully on slow workers.
- **Barrons + MarketWatch are NOT covered** despite being included in
  the WSJ Digital subscription. Verified 2026-05-29: WSJ uses
  PerimeterX (defeatable via `channel="chrome"` + stealth flags) but
  Barrons + MarketWatch use **DataDome**, a materially harder bot
  defense (TLS fingerprinting + behavioral + canvas fingerprinting).
  Even with valid subscriber cookies + real Chrome, DataDome serves
  a 1.5 KB CAPTCHA stub. Bypassing DataDome reliably requires either
  (a) a paid bypass API like ScrapingBee/ZenRows (~$50-100/mo on top
  of subscription), (b) manual session refresh via remote-debugging
  port, or (c) `undetected-chromedriver` (Selenium-based, ~50% reliable
  and an ongoing arms race).
- **Bloomberg is also NOT covered** despite Digital subscription.
  Verified 2026-05-29: Bloomberg uses Auth0 on a separate
  `auth.bloomberg.com` subdomain — EditThisCookie's current-domain
  export only captures `.bloomberg.com` cookies, missing the Auth0
  session state. Even with all bloomberg.com cookies replayed in real
  Chrome, Bloomberg rendered the article in logged-out preview mode
  (~660 char excerpt instead of full body). CSRF-binding compounds
  the issue — Bloomberg's `_reg-csrf-token` is tied to the original
  Chrome session and Playwright's new session rejects the token mismatch.
  Decision 2026-05-29: **ship WSJ only**. Personal Bloomberg subscription
  still valuable for human reading; automation deferred until a paid
  bypass API or different architecture (session-replay daemon) is in
  place. Phase 1 trafilatura still attempts the public path for any
  non-paywalled Barrons/MW/Bloomberg content.

### Rollback

```bash
flyctl secrets unset BROWSER_EXTRACT_ENABLED
```

Cookie env vars can stay set — they're inert when the flag is off.
ARTICLE_EXTRACT_ENABLED keeps working for the Phase 1 path
independently.
