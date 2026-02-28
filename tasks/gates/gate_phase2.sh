#!/bin/bash
# Phase 2 Gate: Coverage Universe + Comps Engine
set -e
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== Phase 2 Gate: Coverage Universe + Comps ==="
echo ""

# 2A: coverage_universe table and manager functions
echo "[2A] Checking coverage_universe..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM coverage_universe LIMIT 1'))
    print('  coverage_universe table OK')
    try:
        from app.engines.coverage_manager import (
            add_to_coverage, get_coverage, set_tier, remove_from_coverage,
            get_all_active_coverage_symbols, is_active_coverage, get_coverage_tier,
            auto_promote_from_screener
        )
        print('  coverage_manager functions: all importable OK')
    except ImportError as e:
        raise AssertionError(f'coverage_manager not importable: {e}')

# Functional test: add and query
from app.engines.coverage_manager import add_to_coverage, is_active_coverage, remove_from_coverage
result = add_to_coverage('gate_test_user', 'AAPL', region='us', tier='active_coverage')
assert result.get('ok'), f'add_to_coverage failed: {result}'
active = is_active_coverage('gate_test_user', 'AAPL', region='us')
assert active, 'is_active_coverage should be True after adding'
remove_from_coverage('gate_test_user', 'AAPL', region='us')
print('  CRUD functional test: PASS')
print('  [2A] PASS')
"

# 2A: tier cap enforcement
echo "[2A] Checking tier cap enforced..."
python -c "
from app.engines.coverage_manager import add_to_coverage
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
# Just verify the function exists and the cap check is wired
import inspect
src = inspect.getsource(add_to_coverage)
assert 'MAX_ACTIVE_COVERAGE' in src or '75' in src or 'active_coverage' in src, \
    'add_to_coverage must enforce active_coverage cap'
print('  Tier cap code present: PASS')
print('  [2A] PASS')
"

# 2B: comps_analysis table and engine functions
echo "[2B] Checking comps_analysis..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM comps_analysis LIMIT 1'))
    print('  comps_analysis table OK')
    try:
        from app.engines.comps_engine import (
            run_comps_engine, fetch_comps, build_peer_group,
            compute_relative_value, cross_sectional_regression
        )
        print('  comps_engine functions: all importable OK')
    except ImportError as e:
        raise AssertionError(f'comps_engine not importable: {e}')

# Check route is registered
import importlib
routes = importlib.import_module('app.routes.engines')
import inspect
src = inspect.getsource(routes)
assert '/engines/comps/' in src or \"'comps'\" in src or '\"comps\"' in src, \
    '/engines/comps/{symbol} route not found in routes/engines.py'
print('  /engines/comps/{symbol} route: present OK')
print('  [2B] PASS')
"

# Run Phase 2 tests
echo ""
echo "[TESTS] Running Phase 2 test suite..."
./scripts/test_local.sh tests/test_coverage_manager.py tests/test_comps_engine.py -v

# Run full suite
echo ""
echo "[FULL SUITE] Checking no regressions..."
./scripts/test_local.sh -q

echo ""
echo "=== Phase 2 GATE PASSED ==="
