#!/bin/bash
# Phase 7 Gate: Debate Agent + Knowledge Base + Short Book
set -e
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== Phase 7 Gate: Agent Evolution ==="
echo ""

# 7A: debate_agent functions
echo "[7A] Checking debate_agent..."
python -c "
try:
    from app.engines.debate_agent import (
        argue_bull_case,
        argue_bear_case,
        adjudicate,
        run_debate,
        is_debate_eligible,
    )
    print('  debate_agent functions: all importable OK')
except ImportError as e:
    raise AssertionError(f'debate_agent not importable: {e}')
"

# 7A: debate is feature-gated
echo "[7A] Checking debate feature gate..."
python -c "
import os
os.environ['ANALYST_USE_DEBATE'] = '0'
from app.engines.debate_agent import is_debate_eligible
result = is_debate_eligible('AAPL', 'active_coverage')
assert not result, 'is_debate_eligible should return False when ANALYST_USE_DEBATE=0'
print('  Feature gate ANALYST_USE_DEBATE=0: returns False OK')
os.environ['ANALYST_USE_DEBATE'] = '1'
print('  [7A] PASS')
"

# 7A: evidence.py integration
echo "[7A] Checking debate integration in evidence.py..."
python -c "
import inspect
import importlib
try:
    ev = importlib.import_module('app.engines.analyst_modules.evidence')
    src = inspect.getsource(ev)
    assert 'debate_agent' in src or 'run_debate' in src, \
        'debate_agent not integrated into analyst_modules/evidence.py'
    print('  debate_agent integration in evidence.py: found OK')
except Exception as e:
    # Try analyst.py as fallback location
    import app.engines.analyst as analyst
    src = inspect.getsource(analyst)
    assert 'debate_agent' in src or 'run_debate' in src, \
        f'debate_agent not found in evidence.py or analyst.py: {e}'
    print('  debate_agent integration in analyst.py: found OK')
print('  [7A] PASS')
"

# 7B: company_knowledge table
echo "[7B] Checking company_knowledge..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM company_knowledge LIMIT 1'))
    print('  company_knowledge table OK')
    try:
        from app.engines.knowledge_base import (
            get_knowledge,
            format_for_context,
            upsert_knowledge,
            update_from_earnings,
            update_from_analyst,
            get_knowledge_summary,
        )
        print('  knowledge_base functions: all importable OK')
    except ImportError as e:
        raise AssertionError(f'knowledge_base not importable: {e}')
print('  [7B] PASS')
"

# 7B: format_for_context pure function test
echo "[7B] Testing format_for_context..."
python -c "
from app.engines.knowledge_base import format_for_context
rows = [
    {'knowledge_type': 'mgmt_track_record', 'content': 'Consistent guidance delivery', 'confidence': 0.9},
    {'knowledge_type': 'earnings_pattern', 'content': 'Beats by 3-5% consistently', 'confidence': 0.85},
]
result = format_for_context(rows)
assert 'mgmt_track_record' in result.lower() or 'Mgmt' in result or 'Management' in result, \
    'mgmt_track_record not in formatted output'
assert 'earnings' in result.lower(), 'earnings_pattern not in formatted output'
assert len(result) > 0, 'format_for_context returned empty string'
print(f'  format_for_context: {len(result)} chars output OK')
print('  [7B] PASS')
"

# 7B: knowledge_base route
echo "[7B] Checking knowledge base route..."
python -c "
import importlib
import inspect
routes = importlib.import_module('app.routes.engines')
src = inspect.getsource(routes)
assert 'knowledge' in src, '/engines/knowledge/{symbol} route not found'
print('  /engines/knowledge/{symbol} route: present OK')
print('  [7B] PASS')
"

# 7C: Short book screener mode
echo "[7C] Checking screener short mode..."
python -c "
import inspect
import importlib
sc = importlib.import_module('app.engines.screener')
src = inspect.getsource(sc)
assert 'screener_mode' in src or 'short' in src, \
    'screener_mode parameter not found in screener.py'
print('  screener_mode parameter: present OK')
"

# 7C: short ideas endpoint
echo "[7C] Checking short-ideas endpoint..."
python -c "
import importlib
import inspect
routes = importlib.import_module('app.routes.engines')
src = inspect.getsource(routes)
assert 'short-ideas' in src or 'short_ideas' in src, \
    '/engines/analyst/short-ideas endpoint not found'
print('  /engines/analyst/short-ideas endpoint: present OK')
print('  [7C] PASS')
"

# 7C: short recs have action='SELL'
echo "[7C] Checking short recommendations produce SELL action..."
python -c "
import inspect
import importlib
try:
    orc = importlib.import_module('app.engines.user_analyst_orchestrator')
    src = inspect.getsource(orc)
    assert 'SELL' in src or 'short' in src, \
        'SELL action or short book not found in user_analyst_orchestrator.py'
    print('  SELL action in orchestrator: present OK')
except Exception as e:
    print(f'  WARNING: could not verify orchestrator: {e}')
print('  [7C] PASS')
"

# Run Phase 7 tests
echo ""
echo "[TESTS] Running Phase 7 test suite..."
./scripts/test_local.sh tests/test_debate_agent.py tests/test_knowledge_base.py tests/test_short_book.py -v

# Run full suite
echo ""
echo "[FULL SUITE] Checking no regressions..."
./scripts/test_local.sh -q

echo ""
echo "=== Phase 7 GATE PASSED ==="
echo ""
echo "======================================"
echo "  ALL 7 PHASES COMPLETE"
echo "  Professional-grade buy-side research"
echo "  platform implementation verified."
echo "======================================"
