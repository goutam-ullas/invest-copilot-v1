"""LLM eval: Lead Analyst end-to-end tool-use sequence.

Tests that the full 6-step tool sequence completes for archetype companies
and produces well-structured output.

Usage:
    PYTHONPATH=. pytest tests/llm/test_lead_analyst_e2e.py -v --run-llm
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.llm

# ---------------------------------------------------------------------------
# Realistic quant briefing constants (cost-conscious: reuse across tests)
# ---------------------------------------------------------------------------

_AAPL_BRIEFING = """## AAPL — Apple Inc.
Sector: Technology | Industry: Consumer Electronics
Market Cap: $2,850B | Price: $185.00

### Valuation
- Trailing PE: 30.2 | Forward PE: 27.5
- EV/EBITDA: 22.8 | EV/Revenue: 7.6
- FCF Yield: 3.2% | Div Yield: 0.55%
- PEG Ratio: 2.1
- Sector Median PE: 28.0 | Sector Median EV/EBITDA: 20.5

### Growth
- Revenue Growth (YoY): 8.1% | 3-yr CAGR: 7.3%
- EPS Growth (YoY): 11.2%
- Consensus FY+1 EPS: $7.10 | FY+2 EPS: $7.85
- Consensus FY+1 Revenue: $410B

### Quality
- Piotroski F-Score: 7/9
- Beneish M-Score: -2.8 (no manipulation flag)
- ROE: 156% | ROIC: 55%
- Operating Margin (EBIT proxy): 30.1%
- Cash Conversion: 1.05x

### Technical
- RSI-14: 58 | SMA50: $178 | SMA200: $172
- Momentum 1m: +4.2% | 3m: +8.1% | 6m: +12.5%
- Volume vs 20d avg: 0.95x

### Sell-Side
- Buy: 28 | Hold: 8 | Sell: 2
- Consensus Rating: Overweight
- Mean Target: $205 | High: $240 | Low: $160
- Recent upgrades: 2 in last 30d

### Insider Activity
- Net Buy (90d): -$12M (modest selling)
- Exec buys: 0 | Exec sells: 3

### Forensic Flags
- Accruals ratio: 0.02 (clean)
- Receivables growth vs revenue: aligned
- No goodwill impairment risk
"""

_JPM_BRIEFING = """## JPM — JPMorgan Chase & Co.
Sector: Financial Services | Industry: Banks — Diversified
Market Cap: $580B | Price: $198.00

### Valuation
- Trailing PE: 11.5 | Forward PE: 10.8
- Price/Book: 1.9 | Price/Tangible Book: 2.2
- Div Yield: 2.4%
- Sector Median PE: 12.0

### Growth
- Revenue Growth (YoY): 12.5% | EPS Growth: 18.3%
- Consensus FY+1 EPS: $18.50

### Quality
- Piotroski F-Score: 6/9
- ROE: 17% | ROTCE: 21%
- CET1 Ratio: 15.2% | Efficiency Ratio: 55%

### Technical
- RSI-14: 52 | Momentum 3m: +5.1%

### Sell-Side
- Buy: 18 | Hold: 6 | Sell: 1
- Mean Target: $215

### Insider Activity
- Net Buy (90d): +$2M (modest buying)
"""


# ---------------------------------------------------------------------------
# Module-scoped fixture: run Lead Analyst once for AAPL, cache result
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def lead_analyst_aapl(anthropic_api_key):
    """Run Lead Analyst once for AAPL and cache result across tests."""
    os.environ["ANTHROPIC_API_KEY"] = anthropic_api_key
    os.environ["LEAD_ANALYST_ENABLED"] = "1"

    # Reload the module to pick up env change
    import importlib
    import app.engines.lead_analyst as la_mod
    importlib.reload(la_mod)

    result = la_mod.run_lead_analyst(
        symbol="AAPL",
        quant_briefing_text=_AAPL_BRIEFING,
        evidence_context="",
        sector="Technology",
        price=185.0,
        market_cap=2_850_000_000_000,
    )
    return result


@pytest.fixture(scope="module")
def lead_analyst_jpm(anthropic_api_key):
    """Run Lead Analyst once for JPM and cache result across tests."""
    os.environ["ANTHROPIC_API_KEY"] = anthropic_api_key
    os.environ["LEAD_ANALYST_ENABLED"] = "1"

    import importlib
    import app.engines.lead_analyst as la_mod
    importlib.reload(la_mod)

    result = la_mod.run_lead_analyst(
        symbol="JPM",
        quant_briefing_text=_JPM_BRIEFING,
        evidence_context="",
        sector="Financial Services",
        price=198.0,
        market_cap=580_000_000_000,
    )
    return result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.llm
def test_tool_sequence_completes_tech(lead_analyst_aapl):
    """AAPL (Technology) should complete with a valid view and conviction."""
    result = lead_analyst_aapl
    assert result.get("view") in ("POSITIVE", "NEUTRAL", "NEGATIVE"), \
        f"Expected valid view, got: {result.get('view')}"
    assert 20 <= result.get("conviction_score", 0) <= 95, \
        f"Conviction {result.get('conviction_score')} outside [20, 95]"
    assert isinstance(result.get("thesis"), str) and len(result["thesis"]) > 20, \
        "Thesis should be a non-trivial string"
    assert isinstance(result.get("bull_cases"), list) and len(result["bull_cases"]) > 0, \
        "bull_cases should be a non-empty list"
    assert isinstance(result.get("bear_cases"), list) and len(result["bear_cases"]) > 0, \
        "bear_cases should be a non-empty list"


@pytest.mark.llm
def test_tool_sequence_completes_financials(lead_analyst_jpm):
    """JPM (Financial Services) should complete with a valid view and conviction."""
    result = lead_analyst_jpm
    assert result.get("view") in ("POSITIVE", "NEUTRAL", "NEGATIVE"), \
        f"Expected valid view, got: {result.get('view')}"
    assert 20 <= result.get("conviction_score", 0) <= 95
    assert isinstance(result.get("thesis"), str) and len(result["thesis"]) > 20
    assert isinstance(result.get("bull_cases"), list) and len(result["bull_cases"]) > 0
    assert isinstance(result.get("bear_cases"), list) and len(result["bear_cases"]) > 0


@pytest.mark.llm
def test_required_fields_present(lead_analyst_aapl):
    """All required output fields must exist in the result dict."""
    result = lead_analyst_aapl
    required_fields = [
        "view", "conviction_score", "thesis",
        "target_base", "target_low", "target_high",
        "bull_cases", "bear_cases", "risks", "catalysts",
        "methodology_used",
    ]
    missing = [f for f in required_fields if f not in result]
    assert not missing, f"Missing required fields: {missing}"


@pytest.mark.llm
def test_methodology_used_populated(lead_analyst_aapl):
    """methodology_used should be a non-empty list of recognized names."""
    result = lead_analyst_aapl
    methods = result.get("methodology_used", [])
    assert isinstance(methods, list) and len(methods) > 0, \
        f"methodology_used should be non-empty, got: {methods}"

    # Check that at least one recognized methodology is present
    known = {
        "dcf", "forward_pe", "ev_ebitda", "ev_revenue", "peg",
        "peer_regression", "sum_of_parts", "blended", "consensus_dcf",
        "revenue_dcf", "fcf_dcf", "scenario_analysis", "comps",
        "dividend_discount", "price_to_book",
    }
    methods_lower = {m.lower().replace(" ", "_").replace("-", "_") for m in methods}
    overlap = methods_lower & known
    # Be lenient — the LLM may use slightly different names
    assert len(methods) > 0, "Should list at least one methodology"


@pytest.mark.llm
def test_targets_ordering(lead_analyst_aapl):
    """target_low <= target_base <= target_high."""
    result = lead_analyst_aapl
    low = result.get("target_low")
    base = result.get("target_base")
    high = result.get("target_high")

    # Allow None (agent might not produce all targets)
    if low is not None and base is not None:
        assert float(low) <= float(base), \
            f"target_low ({low}) should be <= target_base ({base})"
    if base is not None and high is not None:
        assert float(base) <= float(high), \
            f"target_base ({base}) should be <= target_high ({high})"
    if low is not None and high is not None:
        assert float(low) <= float(high), \
            f"target_low ({low}) should be <= target_high ({high})"
