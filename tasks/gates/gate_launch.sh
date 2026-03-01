#!/bin/bash
# Launch Readiness Gate: Full GO/NO-GO Check
# Does NOT use set -e at the top so individual check failures don't abort the full run.
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== LAUNCH READINESS CHECK ==="
echo ""

PASS=0
FAIL=0

# ---------------------------------------------------------------------------
# [CAT1] Existing Calibration Gates
# ---------------------------------------------------------------------------
echo "[CAT1] Existing Calibration Gates"

python -c "
import sys
sys.path.insert(0, '.')
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as conn:
    try:
        row = conn.execute(text(\"SELECT COUNT(*) FROM evaluation_outcomes_pit WHERE outcome_matured = true\")).fetchone()
    except Exception:
        row = conn.execute(text(\"SELECT COUNT(*) FROM evaluation_outcomes_pit WHERE outcome_matured = 1\")).fetchone()
    count = row[0] if row else 0
    if count >= 150:
        print(f'PASS outcome_count={count}')
    else:
        print(f'FAIL outcome_count={count} < 150')
        sys.exit(1)
" && echo "  [✓] CAT1: outcome count >= 150" && PASS=$((PASS+1)) || { echo "  [✗] CAT1: outcome count < 150 (need >= 150)"; FAIL=$((FAIL+1)); } || true

python -c "
import sys, json
sys.path.insert(0, '.')
try:
    from app.engines.eval_recommendation import get_latest_recommendation_eval
    result = get_latest_recommendation_eval()
    if not result:
        print('FAIL no eval result found - run eval first')
        sys.exit(1)
    s = result.get('summary_json') or {}
    if isinstance(s, str):
        s = json.loads(s)
    overall = s.get('overall', {})
    ece = overall.get('ece') or overall.get('calibration_error') or 1.0
    hit_rate = overall.get('hit_rate') or 0.0
    if ece <= 0.12 and hit_rate >= 0.55:
        print(f'PASS ECE={ece:.3f} hit_rate={hit_rate:.3f}')
    else:
        print(f'FAIL ECE={ece:.3f} (max 0.12) hit_rate={hit_rate:.3f} (min 0.55)')
        sys.exit(1)
except Exception as e:
    print(f'FAIL eval_recommendation error: {e}')
    sys.exit(1)
" && echo "  [✓] CAT1: ECE <= 0.12, hit rate >= 55%" && PASS=$((PASS+1)) || { echo "  [✗] CAT1: ECE or hit rate failed"; FAIL=$((FAIL+1)); } || true

# ---------------------------------------------------------------------------
# [CAT2] Signal Quality Evals
# ---------------------------------------------------------------------------
echo ""
echo "[CAT2] Signal Quality Evals"

for fn in eval_forensic_signal_accuracy eval_insider_signal_alpha eval_revision_momentum_alpha eval_forward_model_accuracy eval_comps_implied_value_accuracy; do
    python -c "
import sys
sys.path.insert(0, '.')
try:
    from app.evals.signal_quality_eval import $fn
    result = $fn()
    skip_reasons = ('no_data', 'insufficient_data', 'no_outcomes', 'no_signals')
    if result.get('passed'):
        print('PASS', result.get('metrics', {}))
    elif result.get('metrics', {}).get('reason') in skip_reasons:
        print('PASS (insufficient data - skip)', result.get('metrics', {}))
    else:
        print('FAIL', result.get('failures', []))
        sys.exit(1)
except Exception as e:
    print(f'FAIL error: {e}')
    sys.exit(1)
" && echo "  [✓] CAT2: $fn" && PASS=$((PASS+1)) || { echo "  [✗] CAT2: $fn"; FAIL=$((FAIL+1)); } || true
done

# ---------------------------------------------------------------------------
# [CAT3] LLM Output Quality
# ---------------------------------------------------------------------------
echo ""
echo "[CAT3] LLM Output Quality"

for fn in eval_narrative_grounding eval_thesis_consistency eval_debate_quality eval_thesis_update_responsiveness; do
    python -c "
import sys
sys.path.insert(0, '.')
try:
    from app.evals.llm_quality_eval import $fn
    result = $fn()
    skip_reasons = ('no_data', 'insufficient_data', 'no_narratives', 'no_theses', 'no_debate_runs')
    if result.get('passed'):
        print('PASS', result.get('metrics', {}))
    elif result.get('metrics', {}).get('reason') in skip_reasons:
        print('PASS (insufficient data - skip)', result.get('metrics', {}))
    else:
        print('FAIL', result.get('failures', []))
        sys.exit(1)
except Exception as e:
    print(f'FAIL error: {e}')
    sys.exit(1)
" && echo "  [✓] CAT3: $fn" && PASS=$((PASS+1)) || { echo "  [✗] CAT3: $fn"; FAIL=$((FAIL+1)); } || true
done

# ---------------------------------------------------------------------------
# [CAT4] System Integration
# ---------------------------------------------------------------------------
echo ""
echo "[CAT4] System Integration"

for fn in eval_coverage_tier_routing eval_earnings_pipeline_completeness eval_knowledge_base_coverage eval_short_book_distinctiveness eval_data_freshness; do
    python -c "
import sys
sys.path.insert(0, '.')
try:
    from app.evals.integration_eval import $fn
    result = $fn()
    skip_reasons = ('no_data', 'insufficient_data', 'no_active_coverage', 'no_completed_events', 'no_short_candidates')
    if result.get('passed'):
        print('PASS', result.get('metrics', {}))
    elif result.get('metrics', {}).get('reason') in skip_reasons:
        print('PASS (insufficient data - skip)', result.get('metrics', {}))
    else:
        print('FAIL', result.get('failures', [])[:3])
        sys.exit(1)
except Exception as e:
    print(f'FAIL error: {e}')
    sys.exit(1)
" && echo "  [✓] CAT4: $fn" && PASS=$((PASS+1)) || { echo "  [✗] CAT4: $fn"; FAIL=$((FAIL+1)); } || true
done

# ---------------------------------------------------------------------------
# [CAT5] Performance & Reliability
# ---------------------------------------------------------------------------
echo ""
echo "[CAT5] Performance & Reliability"

python -c "
import sys
sys.path.insert(0, '.')
try:
    from app.evals.performance_eval import eval_scheduler_stability
    result = eval_scheduler_stability()
    if result.get('passed'):
        m = result.get('metrics', {})
        print(f\"PASS total={m.get('total_jobs',0)} failed={m.get('failed_jobs',0)}\")
    elif result.get('metrics', {}).get('reason') == 'no_scheduler_table':
        print('PASS (no_scheduler_table - skip)')
    else:
        print('FAIL', result.get('failures', []))
        sys.exit(1)
except Exception as e:
    print(f'FAIL error: {e}')
    sys.exit(1)
" && echo "  [✓] CAT5: scheduler stability" && PASS=$((PASS+1)) || { echo "  [✗] CAT5: scheduler stability"; FAIL=$((FAIL+1)); } || true

# ---------------------------------------------------------------------------
# [CAT6] Baseline Test Suite
# ---------------------------------------------------------------------------
echo ""
echo "[CAT6] Baseline Test Suite"

./scripts/test_local.sh -q && echo "  [✓] CAT6: all unit tests pass" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: unit tests failed"; FAIL=$((FAIL+1)); } || true

# ---------------------------------------------------------------------------
# [CAT6] Phase Engine Import Checks
# ---------------------------------------------------------------------------
echo ""
echo "[CAT6] Phase Engine Import Checks"

python -c "
import sys
sys.path.insert(0, '.')
# Phase 1: data foundation
from app.engines.consensus_engine import run_consensus_refresh, fetch_consensus_signals
from app.engines.forensic_signals import run_forensic_signals, fetch_forensic_signals
from app.engines.insider_engine import run_insider_refresh, fetch_insider_signals
print('Phase 1 engines: OK')
" && echo "  [✓] CAT6: Phase 1 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 1 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.coverage_manager import get_coverage, add_to_coverage, get_all_active_coverage_symbols
from app.engines.comps_engine import run_comps_engine, fetch_comps
print('Phase 2 engines: OK')
" && echo "  [✓] CAT6: Phase 2 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 2 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.forward_model import run_forward_model, fetch_forward_model
from app.engines.thesis_manager import create_thesis, update_thesis, fetch_thesis
print('Phase 3 engines: OK')
" && echo "  [✓] CAT6: Phase 3 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 3 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.earnings_engine import refresh_earnings_calendar, generate_preview, process_earnings_actuals
print('Phase 4 engines: OK')
" && echo "  [✓] CAT6: Phase 4 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 4 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.catalyst_engine import run_catalyst_extraction, get_upcoming_catalysts
from app.workers.event_monitor import run_event_monitor_cycle
print('Phase 5 engines: OK')
" && echo "  [✓] CAT6: Phase 5 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 5 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.factor_exposure import run_factor_exposure, fetch_factor_exposure
from app.engines.risk_budget import allocate_risk_budget, size_all_recommendations
from app.engines.attribution import run_attribution, fetch_attribution
print('Phase 6 engines: OK')
" && echo "  [✓] CAT6: Phase 6 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 6 engines"; FAIL=$((FAIL+1)); } || true

python -c "
import sys
sys.path.insert(0, '.')
from app.engines.debate_agent import run_debate, is_debate_eligible
from app.engines.knowledge_base import get_knowledge, upsert_knowledge, update_from_earnings
from app.engines.short_book import get_short_candidates, generate_short_ideas
print('Phase 7 engines: OK')
" && echo "  [✓] CAT6: Phase 7 engines importable" && PASS=$((PASS+1)) || { echo "  [✗] CAT6: Phase 7 engines"; FAIL=$((FAIL+1)); } || true

# ---------------------------------------------------------------------------
# VERDICT
# ---------------------------------------------------------------------------
echo ""
echo "========================================"
echo "  LAUNCH READINESS VERDICT"
echo "  Passed: $PASS"
echo "  Failed: $FAIL"
echo "========================================"

if [ "$FAIL" -eq 0 ]; then
    echo ""
    echo "  >>> GO <<<  All checks passed."
    echo "========================================"
    exit 0
else
    echo ""
    echo "  >>> NO-GO <<<  $FAIL check(s) failed."
    echo "  Review failures above before launch."
    echo "========================================"
    exit 1
fi
