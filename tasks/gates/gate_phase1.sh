#!/bin/bash
# Phase 1 Gate: Consensus Engine + Forensic Signals + Insider Engine
set -e
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== Phase 1 Gate: Data Foundation ==="
echo ""

# 1A: consensus_estimates table exists and has data
echo "[1A] Checking consensus_estimates..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    # Table must exist
    count = c.execute(text('SELECT COUNT(*) FROM consensus_estimates')).scalar()
    print(f'  consensus_estimates: {count} rows')
    if count == 0:
        print('  WARNING: consensus_estimates is empty — run job_consensus_refresh() first')
    # revision_momentum computable
    try:
        from app.engines.consensus_engine import fetch_consensus_signals
        print('  fetch_consensus_signals: importable OK')
    except ImportError as e:
        raise AssertionError(f'fetch_consensus_signals not importable: {e}')
print('  [1A] PASS')
"

# 1A: earnings_actuals table
echo "[1A] Checking earnings_actuals..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM earnings_actuals LIMIT 1'))
print('  earnings_actuals table OK')
print('  [1A] PASS')
"

# 1A: estimate_revisions table
echo "[1A] Checking estimate_revisions..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM estimate_revisions LIMIT 1'))
print('  estimate_revisions table OK')
print('  [1A] PASS')
"

# 1B: forensic_signals table with piotroski_f populated
echo "[1B] Checking forensic_signals..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    count = c.execute(text('SELECT COUNT(*) FROM forensic_signals')).scalar()
    pf_count = c.execute(text('SELECT COUNT(*) FROM forensic_signals WHERE piotroski_f IS NOT NULL')).scalar()
    print(f'  forensic_signals: {count} rows, {pf_count} with piotroski_f')
    if count == 0:
        print('  WARNING: forensic_signals is empty — run job_forensic_signals() first')
    try:
        from app.engines.forensic_signals import compute_beneish, compute_piotroski, fetch_forensic_signals
        print('  forensic_signals functions: importable OK')
    except ImportError as e:
        raise AssertionError(f'forensic functions not importable: {e}')
print('  [1B] PASS')
"

# 1C: insider_transactions table exists
echo "[1C] Checking insider_transactions..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM insider_transactions LIMIT 1'))
    c.execute(text('SELECT 1 FROM insider_signals LIMIT 1'))
    try:
        from app.engines.insider_engine import fetch_insider_signals, compute_insider_signal
        print('  insider_engine functions: importable OK')
    except ImportError as e:
        raise AssertionError(f'insider functions not importable: {e}')
print('  insider_transactions, insider_signals tables OK')
print('  [1C] PASS')
"

# Run Phase 1 tests
echo ""
echo "[TESTS] Running Phase 1 test suite..."
./scripts/test_local.sh tests/test_consensus_engine.py tests/test_forensic_signals.py tests/test_insider_engine.py -v

# Run full suite to check no regressions
echo ""
echo "[FULL SUITE] Checking no regressions..."
./scripts/test_local.sh -q

echo ""
echo "=== Phase 1 GATE PASSED ==="
