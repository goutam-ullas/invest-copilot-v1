# Deployment Plan

## Topology
- `apps/web` on Vercel.
- `services/api` on Fly app `api-morning-silence-6501` with process groups:
  - `app`: FastAPI public service.
  - `worker`: durable async workers.
  - `scheduler`: singleton scheduled jobs.
- Neon Postgres for state/queue.
- S3-compatible object store for document artifacts.

## Process Model (Fly)
- Config file: `services/api/fly.toml`
- `release_command` runs DB migrations before each deploy.
- Public traffic routed only to `app` process.
- Scale target:
  - `app=2`
  - `worker=2`
  - `scheduler=1`

## Required Secrets

### Fly (`api-morning-silence-6501`)
- `NEON_CONN_STR`
- `OPENAI_API_KEY`
- `SERVICE_API_KEY`
- `ENABLE_AUTH=true`
- `REQUIRE_USER_LOGIN=true`
- `SUPABASE_URL`
- `SUPABASE_JWT_SECRET`
- `SUPABASE_JWT_AUD=authenticated`
- `DOCLOADER_OBJECT_STORE_ENABLED`
- `DOCLOADER_OBJECT_STORE_BACKEND`
- `DOCLOADER_S3_BUCKET`
- `DOCLOADER_S3_REGION`
- `DOCLOADER_S3_ENDPOINT_URL` (if non-AWS)
- `DOCLOADER_S3_ACCESS_KEY_ID`
- `DOCLOADER_S3_SECRET_ACCESS_KEY`
- `POLYGON_API_KEY`

### GitHub Actions
- `FLY_API_TOKEN`
- `NEON_CONN_STR`
- `OPENAI_API_KEY`
- `SERVICE_API_KEY`
- `SUPABASE_URL`
- `SUPABASE_JWT_SECRET`
- `DOCLOADER_*` secrets above
- `POLYGON_API_KEY`
- `VERCEL_TOKEN`
- `VERCEL_ORG_ID`
- `VERCEL_PROJECT_ID`

## Deploy Commands (Manual)

From repo root:

```bash
cd services/api
./scripts/deploy_fly.sh
```

The script:
1. deploys Fly app with migrations,
2. scales app/worker/scheduler groups,
3. runs post-deploy production gates:
   - Phase-1 refresh (`allow_external=true`)
   - orphaned-run reconciliation
   - strict production validation.

## CI/CD Workflows
- `.github/workflows/ci.yml`
  - API tests
  - web build
- `.github/workflows/deploy-api-fly.yml`
  - deploy API to Fly and run post-deploy gates
- `.github/workflows/deploy-web-vercel.yml`
  - deploy web to Vercel

## Post-Deploy Verification
- `GET /engines/ops/summary`
- `GET /engines/ops/phase1/sources/latest`
- `GET /engines/ops/validation/production/latest`
- `GET /engines/runs?limit=50`

## Rollback
- Fly:
  - `flyctl releases --app api-morning-silence-6501`
  - `flyctl releases rollback <version> --app api-morning-silence-6501`
- Vercel:
  - promote previous deployment in dashboard or CLI.
