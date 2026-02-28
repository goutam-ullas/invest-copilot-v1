#!/bin/bash
# Phase 4 Gate: Earnings Engine
set -e
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== Phase 4 Gate: Earnings Engine ==="
echo ""

# 4A: earnings_calendar table
echo "[4A] Checking earnings_calendar..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM earnings_calendar LIMIT 1'))
    print('  earnings_calendar table OK')
"

# 4A: earnings_events table
echo "[4A] Checking earnings_events..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM earnings_events LIMIT 1'))
    print('  earnings_events table OK')
"

# 4A: Engine functions importable
echo "[4A] Checking earnings_engine functions..."
python -c "
try:
    from app.engines.earnings_engine import (
        refresh_earnings_calendar,
        generate_preview,
        process_earnings_actuals,
        get_upcoming_for_coverage,
        fetch_latest_earnings_event,
    )
    print('  earnings_engine functions: all importable OK')
except ImportError as e:
    raise AssertionError(f'earnings_engine not importable: {e}')
"

# 4A: Scheduler jobs registered
echo "[4A] Checking scheduler jobs..."
python -c "
import inspect
import importlib
scheduler_mod = importlib.import_module('app.workers.scheduler')
src = inspect.getsource(scheduler_mod)
assert 'earnings_calendar' in src or 'job_earnings' in src, \
    'earnings calendar scheduler job not found in scheduler.py'
print('  Earnings scheduler job: present OK')
"

# 4A: Routes registered
echo "[4A] Checking API routes..."
python -c "
import importlib
import inspect
routes = importlib.import_module('app.routes.engines')
src = inspect.getsource(routes)
assert 'earnings' in src, '/engines/earnings routes not found in routes/engines.py'
print('  /engines/earnings routes: present OK')
"

# 4A: Preview action recommendation logic
echo "[4A] Checking action recommendation logic..."
python -c "
import inspect
import importlib
eng_mod = importlib.import_module('app.engines.earnings_engine')
src = inspect.getsource(eng_mod)
# Check the four action recommendations exist
for action in ['maintain', 'add', 'trim', 'exit']:
    assert action in src, f'action recommendation \"{action}\" not found in earnings_engine.py'
print('  Action recommendations (maintain/add/trim/exit): all present OK')
"

# Run Phase 4 tests
echo ""
echo "[TESTS] Running Phase 4 test suite..."
./scripts/test_local.sh tests/test_earnings_engine.py -v

# Run full suite
echo ""
echo "[FULL SUITE] Checking no regressions..."
./scripts/test_local.sh -q

echo ""
echo "=== Phase 4 GATE PASSED ==="
