#!/usr/bin/env bash
set -euo pipefail

APP_NAME="${FLY_APP_NAME:-api-morning-silence-6501}"
REGION="${DEPLOY_REGION:-us}"
WORKDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$WORKDIR"

echo "[deploy] fly app: $APP_NAME"
echo "[deploy] deploying api + worker + scheduler process groups"
flyctl deploy --app "$APP_NAME" --config fly.toml

echo "[deploy] scaling process groups"
flyctl scale count app=2 worker=2 scheduler=1 --app "$APP_NAME" --yes

echo "[deploy] running post-deploy gates"
PYTHONPATH=. python scripts/postdeploy_gate.py --region "$REGION" --allow-external --strict

echo "[deploy] complete"
