#!/bin/bash
# Phase 6 Gate: Factor Exposure + Risk Budget + Attribution
set -e
cd "$(dirname "$0")/../../services/api"
source .venv/bin/activate

echo "=== Phase 6 Gate: Portfolio Intelligence ==="
echo ""

# 6A: portfolio_factor_exposure table
echo "[6A] Checking portfolio_factor_exposure..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM portfolio_factor_exposure LIMIT 1'))
    print('  portfolio_factor_exposure table OK')
    try:
        from app.engines.factor_exposure import (
            run_factor_exposure,
            compute_portfolio_factor_loadings,
            compute_tilts,
            fetch_factor_exposure,
        )
        print('  factor_exposure functions: all importable OK')
    except ImportError as e:
        raise AssertionError(f'factor_exposure not importable: {e}')
print('  [6A] PASS')
"

# 6A: Factor route registered (may be in engines.py or portfolio.py)
echo "[6A] Checking factor exposure route..."
python -c "
import importlib, inspect
found = False
for mod_name in ('app.routes.engines', 'app.routes.portfolio'):
    try:
        src = inspect.getsource(importlib.import_module(mod_name))
        if 'factor-exposure' in src or 'factor_exposure' in src:
            print(f'  factor-exposure route: found in {mod_name} OK')
            found = True
            break
    except Exception:
        pass
assert found, 'factor-exposure route not found in engines.py or portfolio.py'
print('  [6A] PASS')
"

# 6B: risk_budget engine
echo "[6B] Checking risk_budget engine..."
python -c "
try:
    from app.engines.risk_budget import (
        compute_volatility,
        compute_correlation_matrix,
        compute_marginal_risk_contribution,
        allocate_risk_budget,
        size_position,
        size_all_recommendations,
    )
    print('  risk_budget functions: all importable OK')
except ImportError as e:
    raise AssertionError(f'risk_budget not importable: {e}')
"

# 6B: size_position pure logic test (no DB)
echo "[6B] Testing size_position guardrails..."
python -c "
from app.engines.risk_budget import allocate_risk_budget
# Test: high conviction gets more budget
candidates = [
    {'symbol': 'AAPL', 'conviction': 90},
    {'symbol': 'MSFT', 'conviction': 30},
]
budgets = allocate_risk_budget(candidates, total_risk_budget=0.15)
assert budgets['AAPL'] > budgets['MSFT'], \
    f'High conviction should get more budget: AAPL={budgets[\"AAPL\"]:.3f} MSFT={budgets[\"MSFT\"]:.3f}'
print(f'  allocate_risk_budget: AAPL={budgets[\"AAPL\"]:.3f} > MSFT={budgets[\"MSFT\"]:.3f} OK')
print('  [6B] PASS')
"

# 6B: portfolio_constructor integration
echo "[6B] Checking portfolio_constructor integration..."
python -c "
import inspect
import importlib
pc = importlib.import_module('app.engines.portfolio_constructor')
src = inspect.getsource(pc)
assert 'risk_budget' in src or 'PORTFOLIO_USE_RISK_BUDGET' in src, \
    'risk_budget not integrated into portfolio_constructor.py'
print('  portfolio_constructor: risk_budget integration found OK')
print('  [6B] PASS')
"

# 6C: performance_attribution table
echo "[6C] Checking performance_attribution..."
python -c "
from app.db import get_engine
from sqlalchemy import text
eng = get_engine()
with eng.connect() as c:
    c.execute(text('SELECT 1 FROM performance_attribution LIMIT 1'))
    print('  performance_attribution table OK')
    try:
        from app.engines.attribution import (
            brinson_attribution,
            factor_attribution,
            thesis_attribution,
            run_attribution,
            fetch_attribution,
        )
        print('  attribution functions: all importable OK')
    except ImportError as e:
        raise AssertionError(f'attribution not importable: {e}')
print('  [6C] PASS')
"

# 6C: Attribution route
echo "[6C] Checking attribution route..."
python -c "
import importlib
import inspect
routes = importlib.import_module('app.routes.engines')
src = inspect.getsource(routes)
assert 'attribution' in src, '/portfolio/attribution route not found'
print('  /portfolio/attribution route: present OK')
print('  [6C] PASS')
"

# Run Phase 6 tests
echo ""
echo "[TESTS] Running Phase 6 test suite..."
./scripts/test_local.sh tests/test_factor_exposure.py tests/test_risk_budget.py tests/test_attribution.py -v

# Run full suite
echo ""
echo "[FULL SUITE] Checking no regressions..."
./scripts/test_local.sh -q

echo ""
echo "=== Phase 6 GATE PASSED ==="
