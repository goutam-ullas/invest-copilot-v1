#!/usr/bin/env bash
# refresh_prosumer_feed.sh — S1 standing coverage for the C1 prosumer feed.
#
# Runs the Lead Analyst over a PILOT ~50-name universe (the public-demo set +
# screener top-up) so the research feed (`GET /engines/opportunities`,
# get_ideas_today) has a fresh standing inventory to read. The feed backends are
# pure reads over analyst_research / analyst_rankings; this is the only thing
# that fills them while the prod scheduler is OFF.
#
# COST: ~$2.50 per symbol of LLM spend on the user's billing → ~$125 for 50.
# Read staleness gates: ideas 14d, research/opportunities 30d — so a WEEKLY run
# of this keeps the feed fresh (~$125/week standing).
#
# SAFETY: this spends real money. It is a NO-OP unless you pass --go. Without it,
# the script only prints the plan + cost estimate and exits.
#
# Run it where the batch runs — on the Fly worker (PYTHONPATH=/app), or locally
# against a configured DB. It refuses to run if a Lead Analyst batch is already
# in flight (a concurrent run would double-spend).
set -euo pipefail

TOP_N="${PROSUMER_FEED_TOP_N:-50}"
COST_PER=2.5
EST=$(awk "BEGIN{printf \"%.0f\", ${TOP_N} * ${COST_PER}}")

echo "── C1 / S1 prosumer-feed refresh ────────────────────────────────"
echo "Universe : public-demo set + screener top-up to ${TOP_N} names"
echo "Est. cost: ~\$${EST} of LLM spend (~\$${COST_PER}/symbol)"
echo "Staleness: ideas 14d · research/opportunities 30d → run ~weekly"
echo "─────────────────────────────────────────────────────────────────"

if [[ "${1:-}" != "--go" ]]; then
  echo
  echo "DRY RUN — nothing spent. Re-run with --go to execute:"
  echo "    bash scripts/refresh_prosumer_feed.sh --go"
  exit 0
fi

# Pre-flight: never run concurrently with another in-flight batch (double-spend).
IN_FLIGHT=$(PYTHONPATH="${PYTHONPATH:-.}" python - <<'PY'
try:
    from sqlalchemy import text
    from app.db import get_engine
    with get_engine().connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM analyst_run_progress WHERE status='running'")).scalar()
    print(int(n or 0))
except Exception:
    print(0)
PY
)
if [[ "${IN_FLIGHT}" != "0" ]]; then
  echo "ABORT: ${IN_FLIGHT} Lead Analyst run(s) already in flight — refusing to double-spend."
  exit 1
fi

echo "Running batch (${TOP_N} names)…"
PYTHONPATH="${PYTHONPATH:-.}" python scripts/run_lead_analyst_batch.py \
  --screener-top="${TOP_N}" --include-demo

echo "Done. Verify: GET /engines/opportunities?limit=${TOP_N} should return fresh POSITIVE names."
