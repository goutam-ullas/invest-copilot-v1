#!/bin/sh
# =============================================================================
# onboard_symbols.sh — full-coverage data onboarding + Lead Analyst run
# =============================================================================
# Brings a set of symbols up to the latest data architecture (SEC filings,
# transcripts, reportable segments, sell-side ratings history, institutional
# 13F, news + classification, live market/valuation sources), THEN runs the
# Lead Analyst pipeline. This is the generalized form of the BSX onboarding.
#
# Usage (run from /app on the API host, where DB + API keys are in env):
#     sh scripts/onboard_symbols.sh ADBE,ENVX,ENOV,AZN,EOG,PRCT,PYPL,RDDT,TOST,LULU
#
# Recommended invocation (survives SSH drops, logs to a file):
#     nohup sh scripts/onboard_symbols.sh "<SYMS>" > /tmp/onboard.log 2>&1 &
#
# ORDERING IS DELIBERATE:
#   1. Historical/static backfills — idempotent; skip when already present.
#   2. News fetch + SYMBOL-SCOPED classification. Never use the global
#      `--classify` drain (it flushes the entire cross-symbol backlog and can
#      run for many minutes). Classification MUST finish before the LA runs,
#      because the LA briefing reads the classified news block.
#   3. Live-source refresh (price/consensus/technical/forensic/insider/…) +
#      company-profile warm, per symbol.
#   4. Lead Analyst for all symbols. As of the price-freshness fix, the batch
#      re-anchors to the live close before building each briefing.
# =============================================================================
set -u

if [ "$#" -lt 1 ] || [ -z "${1:-}" ]; then
  echo "usage: sh scripts/onboard_symbols.sh SYM1,SYM2,..." >&2
  exit 2
fi

cd /app || exit 1
export PYTHONPATH=.
SYMS="$1"

echo "=== ONBOARD START $(date -u) | symbols=$SYMS ==="
run() { lbl="$1"; shift; echo; echo "##### STEP: $lbl"; "$@" 2>&1; echo "##### exit=$?"; }

# ── 1. Historical / static backfills (comma-separated list supported) ────────
run "calendar"        python scripts/backfill_calendar.py --symbols="$SYMS"
run "sell_side"       python scripts/backfill_sell_side_ratings.py --symbols="$SYMS" --days=365
run "transcripts"     python scripts/backfill_transcripts.py --symbols="$SYMS" --n-quarters=8
run "item_7_and_1"    python scripts/backfill_item_7.py --symbols="$SYMS"
run "item_1a"         python scripts/backfill_item_1a.py --symbols="$SYMS"
run "segments"        python scripts/backfill_informational_segments.py --symbols="$SYMS"
run "institutional"   python scripts/backfill_institutional.py --symbols="$SYMS"

# ── 2. News: fetch, then classify SCOPED to these symbols (before the LA) ─────
run "news_fetch"      python scripts/backfill_news.py --symbols="$SYMS" --years=2 --force
run "news_classify"   python scripts/backfill_news.py --drain-only --symbols="$SYMS"

# ── 3. Live-source refresh + company-profile warm, per symbol ────────────────
OLDIFS="$IFS"; IFS=','
for s in $SYMS; do
  [ -z "$s" ] && continue
  run "live:$s" python -c "from app.engines.pipeline_orchestrator import refresh_stale_sources as r; print('$s', r('$s', sources=['consensus','price','technical','ratings','sentiment','forensic','institutional','comps','insider','forward_model'], region='us'))"
  run "profile:$s" python -c "from app.engines.company_profile import fetch_company_profile as f; print('$s', bool(f('$s')))"
done
IFS="$OLDIFS"

# ── 4. Lead Analyst for all symbols (one batch; price-fresh per symbol) ───────
run "lead_analyst"    python scripts/run_lead_analyst_batch.py --symbols="$SYMS" --force

echo "=== ONBOARD DONE $(date -u) ==="
