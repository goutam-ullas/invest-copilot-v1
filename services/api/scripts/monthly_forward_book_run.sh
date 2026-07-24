#!/usr/bin/env bash
# monthly_forward_book_run.sh — the A1 prop-book monthly cadence (forward ledger + paper book).
#
# Grows the LIVE, sealed track record by ONE anchor: persist a fresh ensemble snapshot for BOTH arms
# (gpt-4o v1 + Claude-Opus frontier), settle matured anchors, then construct + persist the paper book
# (both arms x {ls, long_only}) and settle matured book positions. Leak-proof by construction.
#
# NEVER places a trade or moves money — it writes target weights + sealed predictions only.
#
# COST (LLM spend on your billing): ~$40 per run at ~150 persisted names across BOTH arms
#   (~$8 gpt-4o + ~$32 Opus). The Opus arm is ~80% of the cost. Cheap variants:
#     ARMS=gpt4o  -> ~$8/run (drops the frontier arm)
#     --smoke     -> ~4 names, ~$1 (validation)
#
# SAFETY: NO-OP unless you pass --go. Without it, prints the plan + cost estimate and exits.
#
# Run from services/api. Locally the Python driver loads NEON/keys from the repo .env; on Fly the env is
# already set. Override the interpreter with PYBIN (e.g. a venv python).
set -euo pipefail

MAX_NAMES="${MAX_NAMES:-320}"      # candidate cap; ~45-50% persist -> ~150 names
ARMS="${ARMS:-both}"               # both | gpt4o | opus
PYBIN="${PYBIN:-python}"
SMOKE=""
GO=""
for a in "$@"; do
  case "$a" in
    --go) GO=1 ;;
    --smoke) SMOKE="--smoke" ;;
  esac
done

if [[ -n "$SMOKE" ]]; then EST="~\$1 (smoke, ~4 names)"; else
  case "$ARMS" in
    gpt4o) EST="~\$8 (gpt-4o arm only, ~150 names)" ;;
    opus)  EST="~\$32 (Opus arm only, ~150 names)" ;;
    *)     EST="~\$40 (both arms, ~150 names)" ;;
  esac
fi

echo "── A1 prop-book monthly run ─────────────────────────────────────"
echo "Arms     : ${ARMS}   (gpt-4o v1 + Claude-Opus frontier)"
echo "Breadth  : max_names=${MAX_NAMES}${SMOKE:+  [SMOKE]}"
echo "Steps    : snapshot(both arms) → settle → fund suite {neutral_ls,balanced_lo,growth_lo,defensive_lo}"
echo "           + combined capstone (per arm) → settle_book"
echo "Est. cost: ${EST} of LLM spend on your billing"
echo "Safety   : target weights + sealed predictions only — NO trade, NO money movement"
echo "─────────────────────────────────────────────────────────────────"

if [[ -z "$GO" ]]; then
  echo
  echo "DRY RUN — nothing spent. Re-run with --go to execute:"
  echo "    bash scripts/monthly_forward_book_run.sh --go${SMOKE:+ --smoke}"
  exit 0
fi

echo "Running…"
PYTHONPATH="${PYTHONPATH:-.}" "$PYBIN" scripts/run_monthly_forward_book.py --max-names "$MAX_NAMES" --arms "$ARMS" $SMOKE
echo "Done. Verify: python -m app.evals.forward_ledger book_record  (new anchor sealed for every arm × fund + combined)."
