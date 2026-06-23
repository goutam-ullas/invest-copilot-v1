"""Full-numeric DCF editability — tax/capex/ΔNWC/net_debt/diluted_shares + per-year
margin_path become user-overridable in _project_scenario, thread through
compare_my_assumptions, and round-trip via the Inputs sheet.

Kernel tests are pure (synthetic `historical` dict, no DB). The compare test
reuses the verdict-on-file pattern from test_compare_assumptions.
"""
from __future__ import annotations

import io
import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forward_model import _project_scenario


def _hist() -> dict:
    return {
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
        "ebitda_margin_avg": 0.25,
        "ebitda_margin_latest": 0.25,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.0,
        "latest_revenue": 1.0e10,
        "shares_outstanding": 1.0e9,
        "total_debt": 0.0,
        "cash_and_equivalents": 0.0,
        "hist_roic": 0.15,
        "da_pct_rev": 0.05,
    }


def _price(assumptions=None, **kw) -> float:
    r = _project_scenario(_hist(), "base", None, 0.09, assumptions=assumptions, **kw)
    p = r.get("implied_price") or r.get("implied_price_per_share")
    assert p is not None
    return float(p)


def test_no_overrides_is_invariant():
    """Same inputs, no overrides → identical result (deterministic baseline)."""
    assert _price() == _price()


def test_higher_tax_rate_lowers_price():
    base = _price()
    assert _price({"tax_rate": 0.40}) < base


def test_higher_capex_lowers_price():
    base = _price()
    assert _price({"capex_pct": 0.20}) < base


def test_net_debt_override_lowers_equity():
    base = _price()
    # A large net-debt override shrinks equity value → lower per-share price.
    assert _price({"net_debt": 5.0e9}) < base


def test_more_diluted_shares_lowers_per_share():
    base = _price()
    # Doubling the share count ~halves the per-share price (no re-inflation).
    halved = _price({"diluted_shares": 2.0e9})
    assert halved < base
    assert halved == pytest.approx(base / 2, rel=0.05)


def test_margin_path_raises_price():
    base = _price()
    # An absolute per-year margin path well above the baseline lifts EBITDA → price.
    hi = _price(margin_path=[0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.45])
    assert hi > base


# --- compare_my_assumptions threads the new keys ----------------------------

_ANALYST_W = {"dcf": 0.30, "forward_pe": 0.25, "peer": 0.15, "consensus_pt": 0.30, "peg": 0.0}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, "
            "conviction REAL, target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        ck = {
            "modeling_frame": {"valuation_method_weights": _ANALYST_W},
            "expected_price": 115.0,
            "per_scenario_method_prices_full": {
                "bear": {"dcf_price": 80, "forward_pe_price": 95, "peer_price": 70, "consensus_pt_price": 100, "optionality_added": 0.0},
                "base": {"dcf_price": 100, "forward_pe_price": 120, "peer_price": 90, "consensus_pt_price": 130, "optionality_added": 0.0},
                "bull": {"dcf_price": 140, "forward_pe_price": 160, "peer_price": 120, "consensus_pt_price": 175, "optionality_added": 0.0},
            },
            "per_scenario_blended_prices": {"bear": 90.0, "base": 115.0, "bull": 150.0},
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
            "per_scenario_assumptions": {
                "base": {"growth": 0.14, "margin": 0.24, "wacc": 0.10, "terminal_growth": 0.025, "exit_multiple": 25},
            },
        }
        conn.execute(
            text("INSERT INTO analyst_research (symbol, model_version, run_ts, view, conviction, target_range, checklist_json, thesis_json) "
                 "VALUES (:s,:mv,:ts,:v,:c,:tr,:ck,:th)"),
            {"s": "TEST", "mv": "lead_analyst:v1", "ts": "2026-06-01T00:00:00Z", "v": "POSITIVE", "c": 72,
             "tr": json.dumps({"target_low": 90, "target_base": 115, "target_high": 150}),
             "ck": json.dumps(ck), "th": json.dumps({"thesis": "x"})},
        )
        conn.execute(
            text("INSERT INTO market_price_daily (symbol, region, ts, close, volume) VALUES (:s,'us',:ts,:c,:v)"),
            {"s": "TEST", "ts": "2026-06-01T00:00:00Z", "c": 110.0, "v": 1000},
        )
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def _mock_dcf(monkeypatch):
    import app.engines.forward_model as fm
    import app.engines.consensus_engine as ce
    monkeypatch.setattr(fm, "_extract_historical", lambda symbol, conn: {"ok": True})
    monkeypatch.setattr(fm, "_compute_wacc", lambda symbol, conn, mc: {"wacc": 0.09})
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda symbol: None)
    monkeypatch.setattr(fm, "_project_scenario", lambda **kw: {"implied_price": 120.0 if kw.get("assumptions") else 100.0})


def test_compare_threads_tax_and_skips_absolute_baseline(db_engine, monkeypatch):
    """Editing tax_rate (no analyst baseline) still reprices and shows a diff
    with analyst '—' (None) and no direction."""
    from app.engines import copilot_tools
    _mock_dcf(monkeypatch)
    out = copilot_tools.run_tool(
        "compare_my_assumptions",
        {"symbol": "TEST", "user_assumptions": {"tax_rate": 0.40}},
        user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True
    assert r["matches"] is False
    tax = [d for d in r["diffs"] if d["key"] == "tax_rate"]
    assert len(tax) == 1
    assert tax[0]["analyst_value"] is None      # no baseline → graceful
    assert tax[0]["direction"] is None
    assert r["new_expected"] != r["analyst_expected"]   # repriced (override flowed through)


# --- Excel Inputs-sheet round-trip of the 5 new scalars ---------------------

def test_inputs_sheet_round_trips_new_scalars():
    from openpyxl import Workbook
    from app.engines.model_export import parse_inputs_sheet

    wb = Workbook()
    ws = wb.active
    ws.title = "Inputs"
    ws.append(["Driver", "Bear", "Base", "Bull"])
    rows = [
        ("Revenue growth (CAGR)", 0.10, 0.12, 0.16),
        ("Tax rate", None, 0.18, None),
        ("Capex (% of revenue)", None, 0.06, None),
        ("ΔNWC (% of revenue)", None, 0.03, None),
        ("Net debt", None, 1.5e10, None),
        ("Diluted shares", None, 2.0e9, None),
    ]
    for label, bear, base, bull in rows:
        ws.append([label, bear, base, bull])
    buf = io.BytesIO()
    wb.save(buf)

    parsed = parse_inputs_sheet(buf.getvalue())
    assert parsed["revenue_growth_cagr"] == pytest.approx(0.12)
    assert parsed["tax_rate"] == pytest.approx(0.18)
    assert parsed["capex_pct"] == pytest.approx(0.06)
    assert parsed["nwc_pct"] == pytest.approx(0.03)
    assert parsed["net_debt"] == pytest.approx(1.5e10)
    assert parsed["diluted_shares"] == pytest.approx(2.0e9)
